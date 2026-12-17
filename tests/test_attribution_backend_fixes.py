"""Regression tests for the two attribution backends that fell back to builtin on every story:
fastcoref (its clusters were read as spans when they were strings, and its last release can't
load under transformers 5) and BookNLP (setuptools 82 removed the pkg_resources it imports, and
torch 2.16 refuses the format Google's base weights are saved in).
The fakes copy the real libraries' behaviour, including fastcoref returning strings by default."""
import importlib.util
import json
import os
import pickle
import subprocess
import sys
import types

import pytest

from ficary import attribution
from ficary.tts import Segment


@pytest.fixture(autouse=True)
def _clean_attribution_state(monkeypatch):
    attribution._failed_runs.clear()
    attribution._booknlp_cache.clear()
    monkeypatch.setattr(attribution, "_fastcoref_patched", False)
    yield
    attribution._failed_runs.clear()
    attribution._booknlp_cache.clear()


# ── fastcoref ─────────────────────────────────────────────────────


class _FakeCorefResult:
    """Behaves like fastcoref 2.1.6's CorefResult."""

    def __init__(self, text, clusters):
        self._text = text
        self._clusters = clusters

    def get_clusters(self, as_strings=True):
        # The real default is as_strings=True: mention strings, not character spans.
        if as_strings:
            return [[self._text[start:end] for start, end in cluster] for cluster in self._clusters]
        return [list(cluster) for cluster in self._clusters]


def _install_fake_fastcoref(monkeypatch, clusters_for):
    """Put a fake ``fastcoref`` in sys.modules whose FCoref answers with ``clusters_for(text)``."""

    class FakeFCoref:
        def __init__(self, device="cpu"):
            self.device = device

        def predict(self, texts):
            return [_FakeCorefResult(text, clusters_for(text)) for text in texts]

    module = types.ModuleType("fastcoref")
    module.FCoref = FakeFCoref
    monkeypatch.setitem(sys.modules, "fastcoref", module)
    # The real fastcoref loads spaCy's English model, so the adapter checks
    # for it first and downloads it when it is missing. The fake needs no
    # model, and a machine without one must not try to fetch it.
    monkeypatch.setattr(attribution, "_ensure_spacy_model", lambda *args, **kwargs: True)


def test_fastcoref_maps_a_pronoun_speaker_to_the_named_character(monkeypatch):
    text = 'Anna walked in. "Hello," she said.'
    anna = (text.index("Anna"), text.index("Anna") + len("Anna"))
    she = (text.index("she"), text.index("she") + len("she"))
    _install_fake_fastcoref(monkeypatch, lambda _: [[anna, she]])

    segments = [Segment("Hello,", speaker="she")]
    refined = attribution._refine_with_fastcoref(segments, text)

    assert refined[0].speaker == "Anna"


def test_fastcoref_runs_through_the_dispatcher_without_falling_back(monkeypatch):
    text = 'Ben sat down. "I am tired," he said.'
    ben = (text.index("Ben"), text.index("Ben") + len("Ben"))
    he = (text.index(" he ") + 1, text.index(" he ") + 3)
    _install_fake_fastcoref(monkeypatch, lambda _: [[ben, he]])
    monkeypatch.setattr(attribution, "is_installed", lambda backend: True)

    segments = [Segment("I am tired,", speaker="he")]
    refined = attribution.refine_speakers(segments, text, backend="fastcoref")

    assert not attribution.has_failed("fastcoref")
    assert refined[0].speaker == "Ben"


def _span(text, phrase, after=0):
    """The character span of ``phrase`` in ``text``, searching from ``after``."""
    start = text.index(phrase, after)
    return (start, start + len(phrase))


def test_fastcoref_names_a_speaker_by_name_not_by_a_longer_phrase(monkeypatch):
    # Real fastcoref put "his grandfather and Red" in Red's cluster; as the longest mention it
    # used to become the speaker's name.
    text = 'Red visited his grandfather and Red talked for hours. Red stood. "Bye," he said.'
    cluster = [
        _span(text, "Red"),
        _span(text, "his grandfather and Red"),
        _span(text, "Red", text.index("Red stood")),
        _span(text, "he", text.index("Bye")),
    ]
    _install_fake_fastcoref(monkeypatch, lambda _: [cluster])

    segments = [Segment("Bye,", speaker="he")]
    refined = attribution._refine_with_fastcoref(segments, text)

    assert refined[0].speaker == "Red"


def test_fastcoref_leaves_the_speaker_alone_when_a_cluster_has_no_name(monkeypatch):
    # A cluster of only descriptions and pronouns used to name the speaker "his mom".
    text = 'His mom came in. "Morning," she said.'
    cluster = [_span(text, "His mom"), _span(text, "she")]
    _install_fake_fastcoref(monkeypatch, lambda _: [cluster])

    segments = [Segment("Morning,", speaker="she")]
    refined = attribution._refine_with_fastcoref(segments, text)

    assert refined[0].speaker == "she"


def test_fastcoref_picks_the_name_a_cluster_uses_most():
    names = ["Petunia", "Mrs. Petunia Evans-Verres", "Petunia", "the woman", "Mrs. Figg and Petunia"]
    picked = [name for name in names if attribution._looks_like_a_name(name)]
    assert picked == ["Petunia", "Mrs. Petunia Evans-Verres", "Petunia"]
    for not_a_name in ("his grandfather and Red", "you there. Professor Oak would like you", "the boy", "Toph Bei Fong, the greatest earth bender", ""):
        assert not attribution._looks_like_a_name(not_a_name), not_a_name
    for name in ("Red", "Ludwig van Beethoven", "Mrs. Figg", "Leaf Juniper"):
        assert attribution._looks_like_a_name(name), name


def _install_fake_fcoref_model_class(monkeypatch, model_class):
    """Fake the package path the shim imports: fastcoref.coref_models.modeling_fcoref."""
    package = types.ModuleType("fastcoref")
    package.__path__ = []
    models_package = types.ModuleType("fastcoref.coref_models")
    models_package.__path__ = []
    modeling = types.ModuleType("fastcoref.coref_models.modeling_fcoref")
    modeling.FCorefModel = model_class
    monkeypatch.setitem(sys.modules, "fastcoref", package)
    monkeypatch.setitem(sys.modules, "fastcoref.coref_models", models_package)
    monkeypatch.setitem(sys.modules, "fastcoref.coref_models.modeling_fcoref", modeling)


def test_fastcoref_model_gets_the_attribute_transformers_5_reads(monkeypatch):
    class FCorefModel:
        pass

    _install_fake_fcoref_model_class(monkeypatch, FCorefModel)
    attribution._patch_fastcoref_for_transformers5()

    assert FCorefModel.all_tied_weights_keys == {}


def test_fastcoref_shim_leaves_a_fixed_release_alone(monkeypatch):
    class FCorefModel:
        all_tied_weights_keys = {"head.weight": "embeddings.weight"}

    _install_fake_fcoref_model_class(monkeypatch, FCorefModel)
    attribution._patch_fastcoref_for_transformers5()

    assert FCorefModel.all_tied_weights_keys == {"head.weight": "embeddings.weight"}


def test_fastcoref_shim_is_a_no_op_when_the_class_has_moved(monkeypatch):
    # A plain module, not a package, so the shim's import fails the way it would after a rename.
    monkeypatch.setitem(sys.modules, "fastcoref", types.ModuleType("fastcoref"))
    attribution._patch_fastcoref_for_transformers5()


# ── BookNLP and pkg_resources ─────────────────────────────────────


@pytest.fixture
def no_pkg_resources(monkeypatch):
    """Make ``import pkg_resources`` raise ImportError, as it does on setuptools 82 and later."""
    monkeypatch.setitem(sys.modules, "pkg_resources", None)
    with pytest.raises(ImportError):
        import pkg_resources  # noqa: F401


@pytest.fixture
def fake_booknlp_on_disk(tmp_path, monkeypatch):
    """A booknlp package laid out like the real one: the four modules that need it do
    ``import pkg_resources`` at the top and look up a data file next to themselves."""
    english = tmp_path / "booknlp" / "english"
    english.mkdir(parents=True)
    (tmp_path / "booknlp" / "__init__.py").write_text("")
    (tmp_path / "booknlp" / "booknlp.py").write_text("from booknlp.english import english_booknlp\n")
    (english / "__init__.py").write_text("")
    for name in ("english_booknlp", "entity_tagger", "litbank_coref", "name_coref"):
        (english / f"{name}.py").write_text(
            "import pkg_resources\n"
            "def data_file():\n"
            "    return pkg_resources.resource_filename(__name__, 'data/aliases.txt')\n"
        )
    for loaded in [name for name in sys.modules if name == "booknlp" or name.startswith("booknlp.")]:
        monkeypatch.delitem(sys.modules, loaded)
    # Not syspath_prepend: that helper imports pkg_resources itself.
    monkeypatch.setattr(sys, "path", [str(tmp_path)] + sys.path)
    yield english
    for loaded in [name for name in sys.modules if name == "booknlp" or name.startswith("booknlp.")]:
        del sys.modules[loaded]


def test_booknlp_loads_and_finds_its_data_files_without_pkg_resources(no_pkg_resources, fake_booknlp_on_disk):
    attribution._load_booknlp_modules()

    entity_tagger = sys.modules["booknlp.english.entity_tagger"]
    assert entity_tagger.data_file() == str(fake_booknlp_on_disk / "data" / "aliases.txt")


def test_the_stand_in_is_gone_once_booknlp_has_loaded(no_pkg_resources, fake_booknlp_on_disk):
    attribution._load_booknlp_modules()

    # Anything else that imports pkg_resources later must get the ImportError it would
    # have got anyway, not a module that only has resource_filename.
    with pytest.raises(ImportError):
        import pkg_resources  # noqa: F401
    assert sys.modules["pkg_resources"] is None


def test_a_working_pkg_resources_is_left_alone(monkeypatch):
    real = types.ModuleType("pkg_resources")
    monkeypatch.setitem(sys.modules, "pkg_resources", real)

    with attribution._pkg_resources_for_booknlp_imports():
        import pkg_resources
        assert pkg_resources is real

    assert sys.modules["pkg_resources"] is real


def test_booknlp_modules_load_before_anything_patches_them(monkeypatch):
    calls = []

    class _StopBeforeBookNLP(Exception):
        pass

    def first_patch():
        calls.append("first patch")
        raise _StopBeforeBookNLP

    monkeypatch.setattr(attribution, "_ensure_booknlp_models", lambda size: calls.append("models"))
    monkeypatch.setattr(attribution, "_load_booknlp_modules", lambda: calls.append("load modules"))
    monkeypatch.setattr(attribution, "_patch_booknlp_windows_paths", first_patch)

    with pytest.raises(_StopBeforeBookNLP):
        attribution._get_booknlp_model("small")

    assert calls == ["models", "load modules", "first patch"]


# ── BookNLP and Google's base weights ─────────────────────────────

BASE_MODEL = "google/bert_uncased_L-4_H-256_A-4"

# What torch 2.16 answers when transformers asks it for Google's weights, which are saved in
# the format torch used before 1.6. Earlier torch versions loaded them.
THE_REFUSAL = "Cannot use ``weights_only=True`` with a checkpoint that is not in the zipfile format"


class _FakeBertConfig:
    def __init__(self, name):
        self.name = name

    @classmethod
    def from_pretrained(cls, name):
        return cls(name)


class _FakeBertModel:
    """Behaves like transformers' BertModel where it matters here: built from a config it starts
    in training mode, and ``from_pretrained`` reads the saved weights, which torch 2.16 refuses."""

    asked_for_weights = []

    def __init__(self, config):
        self.config = config
        self.training = True

    def eval(self):
        self.training = False
        return self

    @classmethod
    def from_pretrained(cls, name, *args, **kwargs):
        cls.asked_for_weights.append((name, args, kwargs))
        raise pickle.UnpicklingError(THE_REFUSAL)


BOOKNLP_MODULES_THAT_BUILD_A_BASE_MODEL = ("tagger", "bert_coref_quote_pronouns", "speaker_attribution")

# The line each of the three real modules builds its base model with.
A_MODULE_THAT_BUILDS_A_BASE_MODEL = (
    "from transformers import BertModel\n"
    "def build(name):\n"
    "    return BertModel.from_pretrained(name)\n"
)


def _write_a_booknlp_that_builds_base_models(folder):
    english = folder / "booknlp" / "english"
    english.mkdir(parents=True)
    (folder / "booknlp" / "__init__.py").write_text("")
    (folder / "booknlp" / "booknlp.py").write_text(
        "from booknlp.english import tagger\n"
        "class BookNLP:\n"
        "    def __init__(self, language, settings):\n"
        f"        self.base_model = tagger.build({BASE_MODEL!r})\n"
    )
    (english / "__init__.py").write_text("")
    for name in BOOKNLP_MODULES_THAT_BUILD_A_BASE_MODEL:
        (english / f"{name}.py").write_text(A_MODULE_THAT_BUILDS_A_BASE_MODEL)


@pytest.fixture
def booknlp_that_builds_base_models(tmp_path, monkeypatch):
    """A booknlp package whose three model modules build a base model the way the real ones do,
    beside a transformers whose saved weights torch refuses. Gives the three modules."""
    _write_a_booknlp_that_builds_base_models(tmp_path)
    transformers = types.ModuleType("transformers")
    transformers.BertConfig = _FakeBertConfig
    transformers.BertModel = _FakeBertModel
    monkeypatch.setitem(sys.modules, "transformers", transformers)
    monkeypatch.setattr(_FakeBertModel, "asked_for_weights", [])
    monkeypatch.setattr(attribution, "_booknlp_base_model_patched", False)
    for loaded in [name for name in sys.modules if name == "booknlp" or name.startswith("booknlp.")]:
        monkeypatch.delitem(sys.modules, loaded)
    monkeypatch.setattr(sys, "path", [str(tmp_path)] + sys.path)
    import booknlp.english
    modules = [importlib.import_module(f"booknlp.english.{name}") for name in BOOKNLP_MODULES_THAT_BUILD_A_BASE_MODEL]
    yield modules
    for loaded in [name for name in sys.modules if name == "booknlp" or name.startswith("booknlp.")]:
        del sys.modules[loaded]


def test_booknlp_left_alone_is_refused_googles_weights(booknlp_that_builds_base_models):
    for module in booknlp_that_builds_base_models:
        with pytest.raises(pickle.UnpicklingError):
            module.build(BASE_MODEL)


def test_booknlp_builds_its_base_models_without_reading_googles_weights(booknlp_that_builds_base_models):
    attribution._patch_booknlp_base_model()

    built = [module.build(BASE_MODEL) for module in booknlp_that_builds_base_models]

    assert [model.config.name for model in built] == [BASE_MODEL] * 3
    assert _FakeBertModel.asked_for_weights == []


def test_the_base_model_is_in_eval_mode_as_from_pretrained_leaves_it(booknlp_that_builds_base_models):
    attribution._patch_booknlp_base_model()

    built = [module.build(BASE_MODEL) for module in booknlp_that_builds_base_models]

    assert [model.training for model in built] == [False] * 3


def test_a_call_with_other_arguments_goes_to_the_real_class(booknlp_that_builds_base_models):
    attribution._patch_booknlp_base_model()
    tagger = booknlp_that_builds_base_models[0]

    with pytest.raises(pickle.UnpicklingError):
        tagger.BertModel.from_pretrained(BASE_MODEL, revision="main")

    assert _FakeBertModel.asked_for_weights == [(BASE_MODEL, (), {"revision": "main"})]


def test_the_base_models_are_patched_before_booknlp_is_constructed(booknlp_that_builds_base_models, monkeypatch):
    for step in ("_ensure_booknlp_models", "_load_booknlp_modules", "_patch_booknlp_windows_paths",
                 "_patch_booknlp_state_dict", "_patch_booknlp_text_encoding"):
        monkeypatch.setattr(attribution, step, lambda *args: None)

    model = attribution._get_booknlp_model("small")

    assert model.base_model.config.name == BASE_MODEL
    assert _FakeBertModel.asked_for_weights == []


# The same thing against the real transformers, in a process of its own so that torch is not
# loaded into the test run. The model folder's saved weights are not weights at all, so reading
# them fails under any torch; the first step checks that, and the last that nothing read them.
THE_REAL_LIBRARY_CHECK = r"""
import sys
import transformers
from ficary import attribution
from booknlp.english import tagger

folder = sys.argv[1]
try:
    transformers.BertModel.from_pretrained(folder)
except Exception:
    print("the real from_pretrained fails on these weights")
attribution._patch_booknlp_base_model()
model = tagger.build(folder)
print("built a", type(model).__name__)
print("hidden size", model.config.hidden_size)
print("training", model.training)
print("weights", sum(parameter.numel() for parameter in model.parameters()) > 0)
"""


@pytest.mark.skipif(
    importlib.util.find_spec("transformers") is None or importlib.util.find_spec("torch") is None,
    reason="needs transformers and torch, which only the speech attribution add-ons install",
)
def test_the_real_transformers_builds_a_base_model_whose_saved_weights_cannot_be_read(tmp_path):
    model_folder = tmp_path / "a-base-model"
    model_folder.mkdir()
    (model_folder / "config.json").write_text(json.dumps({
        "model_type": "bert", "vocab_size": 40, "hidden_size": 16, "num_hidden_layers": 1,
        "num_attention_heads": 2, "intermediate_size": 32, "max_position_embeddings": 24,
    }))
    (model_folder / "pytorch_model.bin").write_bytes(b"these are not weights" * 50)
    package_folder = tmp_path / "packages"
    package_folder.mkdir()
    _write_a_booknlp_that_builds_base_models(package_folder)
    repository = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join([str(package_folder), repository])
    environment["HF_HUB_OFFLINE"] = "1"

    finished = subprocess.run(
        [sys.executable, "-c", THE_REAL_LIBRARY_CHECK, str(model_folder)],
        capture_output=True, text=True, env=environment, timeout=300,
    )

    assert finished.returncode == 0, finished.stderr[-2000:]
    assert finished.stdout.splitlines() == [
        "the real from_pretrained fails on these weights",
        "built a BertModel",
        "hidden size 16",
        "training False",
        "weights True",
    ]


# ── BookNLP output parsing ────────────────────────────────────────
#
# The three files in fixtures/booknlp/ are what BookNLP 1.0.8 (small model) actually wrote for
# fixtures/booknlp/passage.txt, an original scene. It has curly quotes before the first line of
# dialogue (BookNLP's "byte" columns are character positions, and reading them as bytes shifts
# everything after the first one), a hyphenated name (BookNLP's own text column would give
# "Ashby - Lowe"), a shopkeeper the scene never names, and a word in straight quotes (a bare "
# token, which the csv module's default quoting misreads). Its right speakers, in order:
# the woman, Margaret, the woman, Tom, Tom, the woman, Margaret, Tom, Tom, Sam. The built-in
# parser gets four; with BookNLP's output read correctly, seven (the never-named shopkeeper's
# lines keep the built-in guess).

BOOKNLP_FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "booknlp")

# Who could be named as a speaker in the scene, in the forms that are right.
SCENE_CHARACTERS = {"Margaret Ashby-Lowe", "Margaret", "Tom", "Sam"}


class _ReplayBookNLP:
    """Stands in for a loaded BookNLP model: process() writes the files the real one wrote."""

    def process(self, infile, outdir, book_id):
        import shutil

        for suffix in ("tokens", "entities", "quotes"):
            shutil.copy(os.path.join(BOOKNLP_FIXTURES, f"book.{suffix}"), os.path.join(outdir, f"{book_id}.{suffix}"))


def _scene_with_booknlp(monkeypatch):
    """The scene's segments before and after BookNLP refinement, run on the recorded output."""
    from ficary import tts

    with open(os.path.join(BOOKNLP_FIXTURES, "passage.txt"), encoding="utf-8") as handle:
        text = handle.read()
    monkeypatch.setattr(attribution, "_ensure_spacy_model", lambda model_name, log_callback=None: True)
    monkeypatch.setattr(attribution, "_get_booknlp_model", lambda model_size: _ReplayBookNLP())
    before = tts.parse_segments(text)
    after = attribution._refine_with_booknlp(tts.parse_segments(text), text, model_size="small")
    return before, after


def test_booknlp_speakers_are_the_scene_characters(monkeypatch):
    _, after = _scene_with_booknlp(monkeypatch)
    speakers = {segment.speaker for segment in after if segment.speaker}
    assert speakers, "BookNLP's output set no speakers at all"
    assert speakers <= SCENE_CHARACTERS, f"not characters of the scene: {speakers - SCENE_CHARACTERS}"


def test_booknlp_output_changes_what_the_builtin_guessed(monkeypatch):
    before, after = _scene_with_booknlp(monkeypatch)
    changed = [(old.speaker, new.speaker) for old, new in zip(before, after) if old.speaker != new.speaker]
    assert changed, "BookNLP's output was parsed but changed no speaker, the bug fixed in 2.20.9"


def test_booknlp_fixes_the_lines_the_builtin_got_wrong(monkeypatch):
    _, after = _scene_with_booknlp(monkeypatch)
    speaker_of = {segment.text: segment.speaker for segment in after if segment.text}
    # Read from BookNLP's quotes and names: right where the built-in parser guessed Margaret,
    # Tom and Sam.
    assert speaker_of["It\u2019s for our mother\u2019s birthday."] == "Tom"
    assert speaker_of["Thank you."] == "Margaret Ashby-Lowe"
    assert speaker_of["Catch,"] == "Tom"
    # The full name is cut from the text, not BookNLP's "Margaret Ashby - Lowe".
    assert speaker_of["The sign says you\u2019re open,"] == "Margaret Ashby-Lowe"


def test_booknlp_leaves_narration_and_unnamed_speakers_alone(monkeypatch):
    before, after = _scene_with_booknlp(monkeypatch)
    for old, new in zip(before, after):
        if not attribution._is_dialogue_segment(old):
            assert new.speaker is None, f"narration given a voice: {new.text!r}"
    # BookNLP takes the sign's "OPEN" for a quote by a chain with no name; it stays unvoiced.
    assert after[1].text == '"OPEN"' and after[1].speaker is None


def test_fastcoref_does_not_give_narration_a_speaker(monkeypatch):
    # 2.20.8 refined every segment without a speaker, narration included, so lines like "the door
    # for his sister on the way out." were read in a character's voice.
    text = "Tom held the door. He smiled at his sister."
    cluster = [_span(text, "Tom"), _span(text, "He"), _span(text, "his")]
    _install_fake_fastcoref(monkeypatch, lambda _: [cluster])

    segments = [Segment("Tom held the door."), Segment("He smiled at his sister.")]
    refined = attribution._refine_with_fastcoref(segments, text)

    assert [segment.speaker for segment in refined] == [None, None]


def test_dialogue_segments_are_told_from_narration():
    assert attribution._is_dialogue_segment(Segment("Hello,", speaker="Tom"))
    assert attribution._is_dialogue_segment(Segment('"Hello,"'))
    assert not attribution._is_dialogue_segment(Segment("The door closed."))
    assert not attribution._is_dialogue_segment(Segment('"'))
