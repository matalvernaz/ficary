"""ficary --make-translation and --check-translation: the file a translator starts from, and what the check tells them about theirs.

The check is meant to say what a person using the translation would meet, in the order it matters: what shows in English because its translation would break, what isn't used until reviewed, and Alt letters lost, doubled or shared by two labels on one screen. The clash part builds the real windows, so those tests need a screen.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import polib
import pytest

from ficary import cli
from ficary import portable
from ficary import translation
from ficary import translation_check

HEADER = """msgid ""
msgstr ""
"Language: {language}\\n"
"MIME-Version: 1.0\\n"
"Content-Type: text/plain; charset=UTF-8\\n"
"Content-Transfer-Encoding: 8bit\\n"
"Plural-Forms: {plural_forms}\\n"

"""

FRENCH_PLURALS = "nplurals=2; plural=(n > 1);"


def write(path: Path, entries: str, *, language: str = "fr", plural_forms: str = FRENCH_PLURALS) -> Path:
    """A language file at ``path``: the header, then ``entries`` as .po text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEADER.format(language=language, plural_forms=plural_forms) + textwrap.dedent(entries), encoding="utf-8")
    return path


def template_keys() -> set[str]:
    template = polib.pofile(str(translation.template_path()), encoding="utf-8")
    return {entry.msgid_with_context for entry in template}


def french_file(entries: str, **header) -> Path:
    return write(translation.user_folder() / "fr.po", entries, **header)


# ── --make-translation ───────────────────────────────────────────


def test_a_new_file_has_every_string_to_translate_with_the_languages_plural_rule():
    path, message = translation_check.make_translation("fr")

    assert path == translation.user_folder() / "fr.po"
    made = polib.pofile(str(path), encoding="utf-8")
    assert {entry.msgid_with_context for entry in made} == template_keys()
    assert made.translated_entries() == []
    assert made.metadata["Language"] == "fr"
    assert made.metadata["Plural-Forms"] == FRENCH_PLURALS
    assert made.metadata["Content-Type"] == "text/plain; charset=UTF-8"
    plurals = [entry for entry in made if entry.msgid_plural]
    assert plurals and all(entry.msgstr_plural == {0: "", 1: ""} for entry in plurals)
    title = made.find("Ficary {version} - Fanfiction Downloader & Reader")
    assert "the main window's title" in title.comment
    assert "python-brace-format" in title.flags
    assert message.startswith(f"Made {path} with {len(template_keys())} strings to translate.")


def test_a_language_whose_plural_rule_isnt_known_gets_englishs_and_is_told_to_check_it():
    path, message = translation_check.make_translation("kw")

    made = polib.pofile(str(path), encoding="utf-8")
    assert made.metadata["Plural-Forms"] == translation_check.ENGLISH_PLURAL_FORMS
    assert "check it is right for this language" in made.header


@pytest.mark.parametrize(
    "code, rule",
    [
        ("pt_BR", "nplurals=2; plural=(n > 1);"),
        ("pt_PT", "nplurals=2; plural=(n != 1);"),
        ("fr_CA", "nplurals=2; plural=(n > 1);"),
        ("ja", "nplurals=1; plural=0;"),
        ("kw", None),
    ],
)
def test_a_regions_plural_rule_is_its_own_or_its_languages(code, rule):
    assert translation_check.plural_forms_for(code) == rule


def test_every_plural_rule_in_the_table_is_one_gettext_can_use():
    for code, rule in translation_check.PLURAL_FORMS.items():
        assert translation._plural_forms_problem(rule) is None, code


@pytest.mark.parametrize(
    "target, said",
    [
        ("en", "English is what Ficary is written in"),
        ("../fr", "isn't a language code"),
        ("français", "isn't a language code"),
    ],
)
def test_english_and_what_isnt_a_code_are_refused(target, said):
    path, message = translation_check.make_translation(target)

    assert path is None
    assert said in message
    assert not translation.user_folder().exists() or list(translation.user_folder().iterdir()) == []


def test_making_it_again_keeps_every_translation_adds_the_new_strings_and_retires_the_old():
    path = french_file('''
        msgid "&Format:"
        msgstr "&Format :"

        msgid "A string this version no longer has"
        msgstr "Une chaîne partie"
    ''')
    old = path.read_text(encoding="utf-8")

    made, message = translation_check.make_translation("fr")

    assert made == path
    refreshed = polib.pofile(str(path), encoding="utf-8")
    assert refreshed.find("&Format:").msgstr == "&Format :"
    assert {entry.msgid_with_context for entry in refreshed if not entry.obsolete} == template_keys()
    [retired] = refreshed.obsolete_entries()
    assert retired.msgid == "A string this version no longer has"
    assert retired.msgstr == "Une chaîne partie"
    assert (path.parent / "fr.po.bak").read_text(encoding="utf-8") == old
    assert f"{len(template_keys()) - 1} added, 1 no longer used" in message


def test_a_file_that_cannot_be_read_is_left_as_it_is():
    path = french_file('''
        msgid "&Format:"
        msgstr "&Format :
    ''')
    old = path.read_bytes()

    made, message = translation_check.make_translation("fr")

    assert made is None
    assert "can't read" in message and "left it as it is" in message
    assert path.read_bytes() == old
    assert not (path.parent / "fr.po.bak").exists()


# ── --check-translation: finding the file ───────────────────────


def test_no_file_for_a_code_says_where_files_go_and_how_to_make_one():
    report, why = translation_check.check("de")

    assert report is None
    assert f"There's no language file for de. Translators' files go in {translation.user_folder()}" in why
    assert "ficary --make-translation de makes one there" in why


def test_a_path_with_no_file_says_so(tmp_path):
    report, why = translation_check.check(str(tmp_path / "fr.po"))

    assert report is None
    assert why == f"There's no language file at {tmp_path / 'fr.po'}."


def test_a_syntax_error_is_reported_with_its_line():
    french_file('''
        msgid "&Format:"
        msgstr "&Format :
    ''')

    report, why = translation_check.check("fr")

    assert report is None
    assert why.startswith(f"Ficary can't read {translation.user_folder() / 'fr.po'}:")
    assert "line" in why


def test_a_code_finds_a_translators_file_before_the_programs(monkeypatch, tmp_path):
    program = tmp_path / "program-locale"
    write(program / "fr.po", "")
    monkeypatch.setattr(translation, "program_folder", lambda: program)
    mine = french_file("")

    assert translation_check.find_language_file("fr") == mine
    assert translation_check.find_language_file("fr-ca") is None


# ── --check-translation: what it finds ───────────────────────────


def test_what_the_check_finds_in_each_string():
    french_file('''
        msgid "&Format:"
        msgstr "&Format :"

        msgid "&Browse..."
        msgstr "Parcourir..."

        msgid "&Download"
        msgstr "&Télé&charger"

        msgid "Ficary {version} - Fanfiction Downloader & Reader"
        msgstr "Ficary {versoin} - Téléchargeur et lecteur"

        msgid "Couldn't reach the server: {error}"
        msgstr "Le serveur ne répond pas."

        msgid "(saved: {library})"
        msgstr "(enregistré : {library}, &x)"

        #, fuzzy
        msgid "&Install..."
        msgstr "&Installer..."

        msgid "Found {count} library."
        msgid_plural "Found {count} libraries."
        msgstr[0] "{count} bibliothèque trouvée."
        msgstr[1] "{count} bibliothèques trouvées."
        msgstr[2] "{count} bibliothèques trouvées !"
    ''', language="de")

    report, why = translation_check.check("fr", alt_letter_clashes=False)

    needs_fixing = "\n".join(report.needs_fixing)
    worth_a_look = "\n".join(report.worth_a_look)
    assert '"&Browse...": the translation "Parcourir..." has no Alt letter' in needs_fixing
    assert '"&Download": the translation "&Télé&charger" has 2 Alt letters, and only one can work' in needs_fixing
    assert "it has {versoin}, which Ficary doesn't fill in here (the English has {version}). It shows in English until that's fixed." in needs_fixing
    assert '"Found {count} library.": it has 3 plural forms where the file\'s Plural-Forms line says 2' in needs_fixing
    assert len(report.needs_fixing) == 4
    assert "it leaves out {error}, so that part of the English won't show" in worth_a_look
    assert 'has an Alt letter where the English has none. If the & is meant to show, write &&.' in worth_a_look
    assert "The header says Language: de, but Ficary goes by the file's name, fr.po, and treats it as fr." in worth_a_look
    assert "it leaves out {version}, so that part of the English won't show" in worth_a_look
    assert len(report.worth_a_look) == 4
    [fuzzy] = report.not_used_until_reviewed
    assert '"&Install...": marked fuzzy, so Ficary shows it in English until the fuzzy mark is taken off.' in fuzzy
    # Every line says where: the line of the file and the English.
    assert all(line.startswith("Line ") for line in report.needs_fixing)
    assert report.translated == 7
    assert report.total == len(template_keys())
    assert report.missing_from_file == report.total - 8
    assert report.exit_status == translation_check.EXIT_NEEDS_FIXING


def test_a_plural_forms_line_gettext_cannot_read_needs_fixing():
    french_file('''
        msgid "&Format:"
        msgstr "&Format :"
    ''', plural_forms="nplurals=2; plural=(n >> );")

    report, why = translation_check.check("fr", alt_letter_clashes=False)

    [problem] = report.needs_fixing
    assert problem.startswith("The Plural-Forms line in the header can't be used: its plural expression doesn't parse")


def test_a_file_with_nothing_wrong_needs_nothing_fixed():
    french_file('''
        msgid "&Format:"
        msgstr "&Format :"

        msgid "A string this version no longer has"
        msgstr "Une chaîne partie"
    ''')

    report, why = translation_check.check("fr", alt_letter_clashes=False)
    text = translation_check.report_text(report)

    assert report.exit_status == translation_check.EXIT_FINE
    total = len(template_keys())
    assert f"1 of {total} strings translated (0%). The other {total - 1} show in English for now." in text
    assert f"This version has {total - 1} strings your file doesn't. ficary --make-translation fr adds them." in text
    assert "Your file has 1 string this version doesn't use. ficary --make-translation fr marks it as no longer used and keeps it at the end." in text
    assert text.endswith("Nothing needs fixing.")
    assert "Needs fixing" not in text


def test_the_report_puts_what_needs_fixing_first():
    french_file('''
        msgid "&Browse..."
        msgstr "Parcourir..."

        msgid "Couldn't reach the server: {error}"
        msgstr "Le serveur ne répond pas."
    ''')

    report, why = translation_check.check("fr", alt_letter_clashes=False)
    text = translation_check.report_text(report)

    assert text.index("Needs fixing (1):") < text.index("Worth a look (1):")
    assert "Nothing needs fixing." not in text


# ── Alt letters that clash in the real windows ───────────────────

needs_a_screen = pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="builds real windows (run under xvfb-run -a)")


@pytest.fixture
def a_library_tab_button(wx_app):
    """A button or check box with an Alt letter on the main window's Library tab, in English: a menu title given its letter clashes there."""
    from ficary import alt_letters
    from ficary import gui

    frame = gui.MainFrame(quiet=True)
    try:
        labels = alt_letters._labelled_controls(frame.library_panel, "library", acting_only=True)
    finally:
        frame.stop_timers()
        frame.Destroy()
    assert labels, "the Library tab has no button with an Alt letter to clash with"
    return labels[0]


@needs_a_screen
def test_clashes_the_translation_makes_need_fixing_and_englishs_are_worth_a_look(a_library_tab_button, monkeypatch):
    from ficary import alt_letters
    from ficary import gui

    # English has had no clash of its own since 2.22.0, so it's given one here: Stop downloads takes Update File's letter.
    monkeypatch.setattr(gui, "STOP_MENU_LABEL", "Stop downloads and &updates")
    button = a_library_tab_button
    button_letter = alt_letters.alt_letter(button.text)
    french_file(f'''
        msgid "&Warn before closing during an active download"
        msgstr "Prévenir en co&urs de téléchargement"

        msgid "&Update File..."
        msgstr "Mettre à jo&ur le fichier..."

        msgid "&Help"
        msgstr "&{button_letter.upper()}ide"
    ''')

    report, why = translation_check.check("fr")

    needs_fixing = "\n".join(report.needs_fixing)
    worth_a_look = "\n".join(report.worth_a_look)
    assert 'On Preferences, General tab, Alt+U is in "Check for &updates automatically on launch" and "Prévenir en co&urs de téléchargement".' in needs_fixing
    assert f'On the Library tab, Alt+{button_letter.upper()} is the letter of the menu "&{button_letter.upper()}ide", but "{button.text}" has it too, so there it presses that instead of opening the menu.' in needs_fixing
    assert 'Alt+U is in "Mettre à jo&ur le fichier..." and "Stop downloads and &updates". English has this clash too.' in worth_a_look
    assert "English has this clash too" not in needs_fixing
    assert report.clashes_checked == "Alt letters were checked against each other on the main window, its menus, the Add Story window and Preferences."


@needs_a_screen
def test_the_check_leaves_the_language_in_use_and_the_data_folder_as_they_were(wx_app):
    french_file('''
        msgid "&Format:"
        msgstr "&Format :"
    ''')
    folder_before = portable._cached_root

    translation_check.check("fr")

    assert translation.current_language() == "en"
    assert portable._cached_root == folder_before
    assert translation._("&Format:") == "&Format:"


@needs_a_screen
def test_the_windows_the_check_builds_are_gone_when_it_returns(wx_app):
    """Gone, not just destroyed: wx deletes a destroyed window at its next idle time, which a program that runs no event loop never has. On Windows the windows left alive outlived the program, and wx printed an error under the report."""
    import wx

    french_file('''
        msgid "&Format:"
        msgstr "&Format :"
    ''')
    # Whatever an earlier test destroyed goes now, so only the check's own windows are counted.
    wx.Yield()
    windows_before = len(wx.GetTopLevelWindows())

    report, why = translation_check.check("fr")

    assert report.clashes_checked.startswith("Alt letters were checked against each other")
    assert len(wx.GetTopLevelWindows()) == windows_before


def test_nothing_translated_is_not_built_for_clashes():
    translation_check.make_translation("fr")

    report, why = translation_check.check("fr")

    assert report.clashes_checked == "Alt letters weren't checked against each other, as nothing is translated yet."


def test_without_a_screen_the_clashes_are_not_checked_and_the_report_says_so(monkeypatch):
    wx = pytest.importorskip("wx")
    monkeypatch.setattr(wx.App, "IsDisplayAvailable", staticmethod(lambda: False))
    french_file('''
        msgid "&Format:"
        msgstr "&Format :"
    ''')

    report, why = translation_check.check("fr")

    assert report.clashes_checked == "Alt letters weren't checked against each other: there's no screen to build the windows on."
    assert report.clashes_checked in translation_check.report_text(report)


# ── The commands ─────────────────────────────────────────────────


@pytest.fixture
def logging_put_back():
    """The commands set the program's logging for a run of their own; put it back for the tests after."""
    import logging

    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    yield
    root.setLevel(level)
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)


def run_command(*arguments) -> int:
    with pytest.raises(SystemExit) as ended:
        cli.main(list(arguments))
    return ended.value.code


def test_the_commands_exit_status_says_whether_anything_needs_fixing(capsys, monkeypatch, logging_put_back):
    wx = pytest.importorskip("wx")
    # The clash check is tested above; here it would only add time.
    monkeypatch.setattr(wx.App, "IsDisplayAvailable", staticmethod(lambda: False))

    assert run_command("--check-translation", "fr") == translation_check.EXIT_NO_FILE
    assert "There's no language file for fr." in capsys.readouterr().out

    assert run_command("--make-translation", "fr") == translation_check.EXIT_FINE
    said = capsys.readouterr().out
    assert said.startswith(f"Made {translation.user_folder() / 'fr.po'} with")
    assert f"Checking {translation.user_folder() / 'fr.po'} against Ficary" in said

    path = translation.user_folder() / "fr.po"
    made = polib.pofile(str(path), encoding="utf-8")
    made.find("&Browse...").msgstr = "Parcourir..."
    made.save(str(path))
    assert run_command("--check-translation", "fr") == translation_check.EXIT_NEEDS_FIXING
    assert '"&Browse...": the translation "Parcourir..." has no Alt letter' in capsys.readouterr().out

    made.find("&Browse...").msgstr = "&Parcourir..."
    made.save(str(path))
    assert run_command("--check-translation", str(path)) == translation_check.EXIT_FINE


@needs_a_screen
def test_the_check_command_runs_on_its_own_and_ends(tmp_path):
    """As a translator runs it: a program of its own with no window open yet, which builds the windows, reports, and ends promptly, saying nothing but the report."""
    template = polib.pofile(str(translation.template_path()), encoding="utf-8")
    language = polib.POFile()
    language.metadata = {"Language": "fr", "MIME-Version": "1.0", "Content-Type": "text/plain; charset=UTF-8", "Content-Transfer-Encoding": "8bit", "Plural-Forms": FRENCH_PLURALS}
    for entry in template:
        if entry.msgid_plural:
            continue
        language.append(polib.POEntry(msgid=entry.msgid, msgctxt=entry.msgctxt, msgstr=entry.msgid))
    path = tmp_path / "files" / "fr.po"
    path.parent.mkdir()
    language.save(str(path))
    home = tmp_path / "home"
    home.mkdir()

    finished = subprocess.run(
        [sys.executable, "-m", "ficary", "--check-translation", str(path)],
        env=dict(os.environ, HOME=str(home)),
        capture_output=True,
        text=True,
        timeout=120,
    )

    said = [line for line in finished.stdout.splitlines() if line.strip()]
    assert said[0] == f"Checking {path} against Ficary {__import__('ficary').__version__}."
    assert said[-1] == "Nothing needs fixing."
    # The windows were built and their letters checked: a copy of English has no clash, as English has none.
    assert "Alt letters were checked against each other on the main window, its menus, the Add Story window and Preferences." in finished.stdout
    assert "Alt+" not in finished.stdout
    assert finished.returncode == translation_check.EXIT_FINE
    # Two things have been heard here: the main window's start banner, logged where the windows open, until the windows left the program's logging alone; and on Windows, under the report, wx's error at exit about the windows the check had destroyed but wx had not yet deleted.
    assert finished.stderr == ""
