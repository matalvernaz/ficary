"""tools/translation_template.py: the template translators start from, and the mistakes in the code that would show English, or nothing, to someone using a translation.

The last test holds the committed template to the code: a string wrapped for translation and not in ficary/locale/ficary.pot is a string no translator is ever asked for.
"""

from __future__ import annotations

import importlib.util
import sys
import textwrap
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPOSITORY_ROOT / "tools" / "translation_template.py"
specification = importlib.util.spec_from_file_location("translation_template", SCRIPT)
translation_template = importlib.util.module_from_spec(specification)
# Its dataclasses look their module up by name while the class is made.
sys.modules[specification.name] = translation_template
specification.loader.exec_module(translation_template)


def read(tmp_path, source, name="module.py"):
    """Read one module with ``source`` as the whole package."""
    package = tmp_path / "ficary"
    package.mkdir(exist_ok=True)
    (package / name).write_text(textwrap.dedent(source), encoding="utf-8")
    return translation_template.read_package(package)


def test_strings_come_out_once_each_with_every_place_and_the_translators_note(tmp_path):
    reading = read(tmp_path, '''
        from .translation import _, ngettext, pgettext

        def build():
            # Translators: the title of the window.
            title = _("Preferences")
            again = _("Preferences")
            # An ordinary comment, not for translators.
            name = _("Library")
            count = ngettext("{count} story", "{count} stories", 2)
            verb = pgettext("verb", "Update")
            joined = _("Two halves "
                       "of one sentence")
            return title, again, name, count, verb, joined
    ''')

    assert reading.mistakes == []
    by_text = {message.message: message for message in reading.messages}
    assert [message.message for message in reading.messages] == ["Preferences", "Library", "{count} story", "Update", "Two halves of one sentence"]
    assert by_text["Preferences"].places == [("ficary/module.py", 6), ("ficary/module.py", 7)]
    assert by_text["Preferences"].notes == ["the title of the window."]
    assert by_text["Library"].notes == []
    assert by_text["{count} story"].plural == "{count} stories"
    assert by_text["Update"].context == "verb"


def test_a_module_level_constant_is_marked_with_n_and_translated_where_it_is_shown(tmp_path):
    reading = read(tmp_path, '''
        from .translation import _, N_

        LABELS = [N_("Keep them"), N_("Leave them out")]

        def choices():
            return [_(label) for label in LABELS]
    ''')

    assert reading.mistakes == []
    assert [message.message for message in reading.messages] == ["Keep them", "Leave them out"]


@pytest.mark.parametrize(
    "source",
    [
        'TITLE = _("Preferences")',
        'class Window:\n    title = _("Preferences")',
        'def build(title=_("Preferences")):\n    return title',
        'def build(*, title=_("Preferences")):\n    return title',
        'build = lambda title=_("Preferences"): title',
        'LABELS = {"a": ngettext("{count} story", "{count} stories", 1)}',
    ],
)
def test_translating_at_import_time_is_a_mistake(tmp_path, source):
    reading = read(tmp_path, "from .translation import _, ngettext\n" + source + "\n")

    assert len(reading.mistakes) == 1
    assert "imported, before the language is chosen" in reading.mistakes[0]


def test_translating_inside_a_function_or_a_lambdas_body_is_fine(tmp_path):
    reading = read(tmp_path, '''
        from .translation import _

        class Window:
            def title(self):
                return _("Preferences")

        label = lambda: _("Library")
    ''')

    assert reading.mistakes == []


@pytest.mark.parametrize(
    "line",
    [
        "for _ in range(3):\n        pass",
        "_ = 5",
        "_, second = (1, 2)",
        "with open('x') as _:\n        pass",
        "try:\n        pass\n    except ValueError as _:\n        pass",
        "import os as _",
        "total = (_ := 4)",
    ],
)
def test_reusing_underscore_in_a_module_that_imports_it_is_a_mistake(tmp_path, line):
    reading = read(tmp_path, f"from .translation import _\n\ndef build():\n    {line}\n    return _('Library')\n")

    assert len(reading.mistakes) == 1
    assert "hides the translation function" in reading.mistakes[0]


def test_underscore_as_a_parameter_is_a_mistake(tmp_path):
    reading = read(tmp_path, "from .translation import _\n\ndef build(_):\n    return _('Library')\n")

    assert len(reading.mistakes) == 1


def test_underscore_in_a_comprehension_or_a_module_without_translation_is_fine(tmp_path):
    reading = read(tmp_path, '''
        from .translation import _

        def build(items):
            count = sum(1 for _ in items)
            return _("Library"), count
    ''')
    other = read(tmp_path, "def build():\n    for _ in range(3):\n        pass\n", name="other.py")

    assert reading.mistakes == []
    assert other.mistakes == []


@pytest.mark.parametrize(
    "call",
    [
        '_(f"Saved {title}")',
        '_("Saved " + title)',
        '_("Saved {title}".format(title=title))',
        'N_(title)',
        'ngettext(title, "{count} stories", 2)',
        'pgettext(title, "Update")',
    ],
)
def test_anything_but_a_plain_string_gives_a_translator_nothing(tmp_path, call):
    reading = read(tmp_path, f"from .translation import _, N_, ngettext, pgettext\n\ndef build(title):\n    return {call}\n")

    assert len(reading.mistakes) == 1
    assert "plain string literals" in reading.mistakes[0]


def test_translating_a_name_is_the_other_half_of_n_and_adds_nothing(tmp_path):
    reading = read(tmp_path, '''
        from .translation import _

        def build(label, labels, window):
            return _(label), _(labels[0]), _(window.label)
    ''')

    assert reading.mistakes == []
    assert reading.messages == []


def test_a_field_with_no_name_is_a_mistake(tmp_path):
    reading = read(tmp_path, '''
        from .translation import _

        def build():
            return _("{} of {}"), _("{done} of {total}")
    ''')

    assert len(reading.mistakes) == 1
    assert "{} with no name" in reading.mistakes[0]


def test_one_string_with_and_without_a_plural_is_a_mistake(tmp_path):
    reading = read(tmp_path, '''
        from .translation import _, ngettext

        def build(count):
            return _("{count} stories"), ngettext("{count} story", "{count} stories", count), ngettext("{count} stories", "{count} storeys", count)
    ''')

    assert len(reading.mistakes) == 1
    assert "with and without a plural" in reading.mistakes[0]


def test_the_template_flags_fields_for_poedit_and_leaves_every_translation_empty(tmp_path):
    import polib

    reading = read(tmp_path, '''
        from .translation import _, ngettext

        def build(count):
            # Translators: shown after a download.
            return _("Saved {title}"), _("Library"), ngettext("{count} story", "{count} stories", count)
    ''')

    template = polib.pofile(translation_template.template_text(reading))

    entries = {entry.msgid: entry for entry in template}
    assert entries["Saved {title}"].flags == ["python-brace-format"]
    assert entries["Saved {title}"].comment == "shown after a download."
    assert entries["Saved {title}"].occurrences == [("ficary/module.py", "6")]
    assert entries["Library"].flags == []
    assert entries["{count} story"].msgstr_plural == {0: "", 1: ""}
    assert all(not entry.translated() for entry in template)
    assert template.metadata["Content-Type"] == "text/plain; charset=UTF-8"
    assert "POT-Creation-Date" not in template.metadata


def test_the_committed_template_is_current_and_the_code_has_no_translation_mistakes():
    """Run python tools/translation_template.py when this fails on the template."""
    reading = translation_template.read_package()

    assert reading.mistakes == []
    committed = translation_template.TEMPLATE_PATH.read_text(encoding="utf-8")
    assert committed == translation_template.template_text(reading), "ficary/locale/ficary.pot is out of date: run python tools/translation_template.py"
