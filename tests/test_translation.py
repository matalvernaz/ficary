"""The language Ficary's words are shown in: finding language files, choosing one, reading it, and leaving in English what a translation would break (ficary/translation.py)."""

from __future__ import annotations

import pytest

from ficary import portable
from ficary import translation
from ficary.translation import _, ngettext, pgettext

FRENCH_HEADER = '''msgid ""
msgstr ""
"Language: fr\\n"
"MIME-Version: 1.0\\n"
"Content-Type: text/plain; charset=UTF-8\\n"
"Content-Transfer-Encoding: 8bit\\n"
"Plural-Forms: nplurals=2; plural=(n > 1);\\n"
'''


def write_language(folder, code, body, header=FRENCH_HEADER, *, encoding="utf-8", prefix=b""):
    """Write a language file ``code``.po into ``folder`` and return its path."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{code}.po"
    path.write_bytes(prefix + (header + "\n" + body).encode(encoding))
    return path


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """A program folder and the user's languages folder, both empty, as (program, user)."""
    program = tmp_path / "program-locale"
    program.mkdir()
    monkeypatch.setattr(translation, "program_folder", lambda: program)
    user = portable.portable_root() / translation.USER_FOLDER_NAME
    return program, user


@pytest.fixture
def computer(monkeypatch):
    """Set what the computer says its languages are: call it with a list."""

    def set_languages(languages):
        monkeypatch.setattr(translation, "computer_languages", lambda: list(languages))

    set_languages([])
    return set_languages


# ── Codes ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("fr", "fr"),
        ("FR", "fr"),
        ("pt-br", "pt_BR"),
        ("pt_BR", "pt_BR"),
        ("fr_FR.UTF-8", "fr_FR"),
        ("de_DE@euro", "de_DE"),
        ("zh-hans-cn", "zh_Hans_CN"),
        ("es_419", "es_419"),
        ("ast", "ast"),
        ("", None),
        ("C", None),
        ("C.UTF-8", None),
        ("french", None),
        ("fr_FRANCE", None),
        ("ficary", None),
    ],
)
def test_codes_are_spelled_the_way_gettext_spells_them(text, code):
    assert translation.normalize_code(text) == code


def test_a_regional_code_falls_back_to_its_language():
    assert translation.candidates("pt_BR") == ["pt_BR", "pt"]
    assert translation.candidates("zh_Hans_CN") == ["zh_Hans_CN", "zh_Hans", "zh"]
    assert translation.candidates("fr") == ["fr"]


# ── Which languages there are ─────────────────────────────────────


def test_languages_come_from_both_folders_and_the_translators_file_wins(folders):
    program, user = folders
    write_language(program, "fr", "")
    write_language(program, "de", "")
    write_language(user, "fr", "")
    write_language(user, "pt-BR", "")
    (user / "notes.po").write_text("not a language", encoding="utf-8")
    (user / "fr.mo").write_bytes(b"compiled")
    (user / "en.po").write_text("", encoding="utf-8")

    found = translation.available_languages()

    assert sorted(found) == ["de", "fr", "pt_BR"]
    assert found["fr"] == user / "fr.po"
    assert found["de"] == program / "de.po"


def test_no_languages_folder_means_no_languages(folders):
    assert translation.available_languages() == {}


# ── Choosing ───────────────────────────────────────────────────────


def test_the_setting_picks_its_language_and_falls_back_from_region_to_language(folders):
    _program, user = folders
    french = write_language(user, "fr", "")

    assert translation.resolve("fr") == ("fr", french)
    assert translation.resolve("fr_CA") == ("fr", french)
    assert translation.resolve("de") == ("en", None)
    assert translation.resolve("en") == ("en", None)


def test_the_computers_language_is_used_when_the_setting_is_empty(folders, computer):
    _program, user = folders
    french = write_language(user, "fr", "")
    german = write_language(user, "de", "")

    computer(["fr_BE"])
    assert translation.resolve("") == ("fr", french)
    computer(["it_IT", "de_AT"])
    assert translation.resolve("") == ("de", german)
    computer([])
    assert translation.resolve("") == ("en", None)


def test_a_computer_set_to_english_gets_english_before_any_later_language(folders, computer):
    _program, user = folders
    write_language(user, "fr", "")

    computer(["en_US", "fr_FR"])

    assert translation.resolve("") == ("en", None)


@pytest.mark.parametrize(
    ("variables", "languages"),
    [
        ({"LANGUAGE": "fr_CA:fr:en", "LANG": "de_DE.UTF-8"}, ["fr_CA", "fr", "en"]),
        ({"LC_ALL": "pt_BR.UTF-8", "LANG": "de_DE.UTF-8"}, ["pt_BR"]),
        ({"LC_MESSAGES": "es_ES.UTF-8"}, ["es_ES"]),
        ({"LANG": "nl_NL.UTF-8"}, ["nl_NL"]),
        ({"LC_ALL": "C", "LANG": "de_DE.UTF-8"}, []),
        ({"LANG": "C.UTF-8"}, []),
        ({}, []),
    ],
)
def test_on_linux_the_computers_language_is_gettexts_environment(monkeypatch, variables, languages):
    monkeypatch.setattr(translation.sys, "platform", "linux")
    for variable in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(variable, raising=False)
    for variable, value in variables.items():
        monkeypatch.setenv(variable, value)

    assert translation.computer_languages() == languages


@pytest.mark.skipif(translation.sys.platform != "win32", reason="asks Windows itself")
def test_on_windows_the_computers_language_is_windows_own():
    languages = translation.computer_languages()

    assert len(languages) == 1
    assert translation.normalize_code(languages[0]) == languages[0]


# ── Reading a file ────────────────────────────────────────────────


FRENCH_BODY = '''
msgid "&Preferences..."
msgstr "&Préférences..."

msgid "Library"
msgstr "Bibliothèque"

#, fuzzy
msgid "Search"
msgstr "Recherche douteuse"

msgid "Watchlist"
msgstr ""

msgid "{count} story downloaded"
msgid_plural "{count} stories downloaded"
msgstr[0] "{count} histoire téléchargée"
msgstr[1] "{count} histoires téléchargées"

msgctxt "verb"
msgid "Update"
msgstr "Mettre à jour"

msgid "Update"
msgstr "Mise à jour"

msgid "Saved {title} to {folder}"
msgstr "{title} enregistré dans {dossier}"

msgid "Ficary {version}"
msgstr "Ficary {version"

msgid "Downloaded {title} by {author}"
msgstr "{title} téléchargé"

#~ msgid "Gone"
#~ msgstr "Parti"
'''


def test_a_language_file_translates_words_plurals_and_contexts(folders):
    _program, user = folders
    write_language(user, "fr", FRENCH_BODY)

    assert translation.use_language("fr") == "fr"

    assert translation.current_language() == "fr"
    assert _("&Preferences...") == "&Préférences..."
    assert _("Library") == "Bibliothèque"
    assert ngettext("{count} story downloaded", "{count} stories downloaded", 1) == "{count} histoire téléchargée"
    assert ngettext("{count} story downloaded", "{count} stories downloaded", 5) == "{count} histoires téléchargées"
    # French counts nothing as one: the file's own plural rule is the one used.
    assert ngettext("{count} story downloaded", "{count} stories downloaded", 0) == "{count} histoire téléchargée"
    assert pgettext("verb", "Update") == "Mettre à jour"
    assert _("Update") == "Mise à jour"


def test_untranslated_fuzzy_and_obsolete_strings_stay_in_english(folders):
    _program, user = folders
    write_language(user, "fr", FRENCH_BODY)

    translation.use_language("fr")

    assert _("Search") == "Search"
    assert _("Watchlist") == "Watchlist"
    assert _("Gone") == "Gone"
    assert _("Something the file never had") == "Something the file never had"


def test_a_translation_that_would_break_stays_in_english_and_the_rest_still_load(folders):
    """A field the program doesn't fill in raises KeyError where the string is shown, and a lone brace raises ValueError: both strings stay English. Leaving a field out only hides that value, so it loads."""
    _program, user = folders
    path = write_language(user, "fr", FRENCH_BODY)

    translation.use_language("fr")

    assert _("Saved {title} to {folder}") == "Saved {title} to {folder}"
    assert _("Ficary {version}") == "Ficary {version}"
    assert _("Downloaded {title} by {author}") == "{title} téléchargé"
    assert _("Library") == "Bibliothèque"
    warnings = translation.warnings_at_start()
    assert len(warnings) == 1
    assert "2 strings are shown in English" in warnings[0]
    assert str(path) in warnings[0]
    assert "ficary --check-translation fr" in warnings[0]


def test_what_was_left_in_english_says_why(folders):
    _program, user = folders
    path = write_language(user, "fr", FRENCH_BODY)

    loaded = translation.load_language(path)

    reasons = {entry.msgid: [problem.message for problem in problems] for entry, problems in loaded.left_in_english}
    assert set(reasons) == {"Saved {title} to {folder}", "Ficary {version}"}
    assert "{dossier}" in reasons["Saved {title} to {folder}"][0]
    assert "{folder}" in reasons["Saved {title} to {folder}"][0]
    assert "braces" in reasons["Ficary {version}"][0]


def test_a_plural_form_with_a_field_the_program_lacks_stays_in_english(folders):
    _program, user = folders
    write_language(user, "fr", '''
msgid "{count} story"
msgid_plural "{count} stories"
msgstr[0] "Une histoire"
msgstr[1] "{nombre} histoires"
''')

    translation.use_language("fr")

    assert ngettext("{count} story", "{count} stories", 1) == "{count} story"
    assert ngettext("{count} story", "{count} stories", 3) == "{count} stories"


def test_a_singular_that_leaves_out_the_count_is_fine(folders):
    _program, user = folders
    write_language(user, "fr", '''
msgid "{count} story"
msgid_plural "{count} stories"
msgstr[0] "Une histoire"
msgstr[1] "{count} histoires"
''')

    translation.use_language("fr")

    assert ngettext("{count} story", "{count} stories", 1) == "Une histoire"
    assert translation.warnings_at_start() == []


def test_a_plural_rule_gettext_cant_read_falls_back_to_the_english_rule_and_says_so(folders):
    _program, user = folders
    header = FRENCH_HEADER.replace("nplurals=2; plural=(n > 1);", "plural=(n > 1); nplurals=2;")
    write_language(user, "fr", '''
msgid "Library"
msgstr "Bibliothèque"

msgid "{count} story"
msgid_plural "{count} stories"
msgstr[0] "{count} histoire"
msgstr[1] "{count} histoires"
''', header=header)

    translation.use_language("fr")

    assert _("Library") == "Bibliothèque"
    assert ngettext("{count} story", "{count} stories", 0) == "{count} histoires"
    warnings = translation.warnings_at_start()
    assert len(warnings) == 1
    assert "Plural-Forms" in warnings[0]


def test_a_file_that_doesnt_parse_leaves_ficary_in_english_and_names_the_line(folders):
    _program, user = folders
    path = write_language(user, "fr", '''
msgid "Library"
msgstr "Bibliothèque"

msgid "Search"
this line is not po
''')

    assert translation.use_language("fr") == "en"

    assert _("Library") == "Library"
    warnings = translation.warnings_at_start()
    assert len(warnings) == 1
    assert str(path) in warnings[0]
    assert "line" in warnings[0]


@pytest.mark.parametrize(
    "lines, broken",
    [
        ('msgstr "Bibliothèque', 13),
        # The quote at the end is one inside the text, written \", so the text has no end.
        ('msgstr "Bibliothèque \\"', 13),
        ("msgstr Bibliothèque", 13),
        ("msgstr", 13),
        ('msgstr ""\n"Biblio\n"thèque"', 14),
        ('msgstr "Bibliothèque"\n\n#~ msgid "Gone"\n#~ msgstr "Parti', 16),
    ],
)
def test_a_string_missing_a_quote_leaves_ficary_in_english_and_names_the_line(folders, lines, broken):
    """polib alone reads such a line, taking its first and last letters for the quotes: the translation lost its last letter and nobody was told. gettext's own tools refuse the file."""
    _program, user = folders
    path = write_language(user, "fr", f'msgid "Search"\nmsgstr "Rechercher"\n\nmsgid "Library"\n{lines}\n')

    assert translation.use_language("fr") == "en"

    [warning] = translation.warnings_at_start()
    assert str(path) in warning
    assert f'line {broken}: its text must be between double quotes, "like this", and a quote inside it is written \\"' in warning


def test_quotes_inside_a_string_continued_lines_and_old_entries_read_as_ever(folders):
    _program, user = folders
    write_language(user, "fr", '''
#, fuzzy
#| msgid "Old search
msgid "Search"
msgstr "Rechercher"

msgid ""
"Library"
msgstr ""
"Biblio"
"thèque \\"à moi\\" \\\\"

#~ msgid "Gone"
#~ msgstr "Parti"
''')

    assert translation.use_language("fr") == "fr"

    assert _("Library") == 'Bibliothèque "à moi" \\'
    assert _("Search") == "Search"
    assert translation.warnings_at_start() == []


def test_a_file_not_saved_as_utf8_says_so(folders):
    _program, user = folders
    write_language(user, "fr", 'msgid "Library"\nmsgstr "Bibliothèque"\n', encoding="cp1252")

    assert translation.use_language("fr") == "en"

    assert "UTF-8" in translation.warnings_at_start()[0]


def test_a_byte_order_mark_and_windows_line_ends_are_fine(folders):
    _program, user = folders
    body = 'msgid "Library"\r\nmsgstr "Bibliothèque"\r\n'
    header = FRENCH_HEADER.replace("\n", "\r\n")
    write_language(user, "fr", body, header=header, prefix=b"\xef\xbb\xbf")

    assert translation.use_language("fr") == "fr"

    assert _("Library") == "Bibliothèque"
    assert translation.warnings_at_start() == []


def test_a_chosen_language_whose_file_has_gone_is_english_and_says_where_files_go(folders):
    _program, user = folders

    assert translation.use_language("fr") == "en"

    warnings = translation.warnings_at_start()
    assert len(warnings) == 1
    assert "no language file for fr" in warnings[0]
    assert str(user) in warnings[0]


def test_english_and_a_language_with_no_file_from_the_computer_say_nothing(folders, computer):
    computer(["de_DE"])

    assert translation.use_language("") == "en"
    assert translation.use_language("en") == "en"

    assert translation.warnings_at_start() == []


def test_switching_back_to_english_drops_the_translation(folders):
    _program, user = folders
    write_language(user, "fr", FRENCH_BODY)
    translation.use_language("fr")

    translation.use_language("en")

    assert _("Library") == "Library"
    assert translation.current_language() == "en"


@pytest.mark.parametrize(
    ("text", "fields"),
    [
        ("Library", set()),
        ("{count} stories", {"count"}),
        ("{title} by {author}", {"title", "author"}),
        ("{count:,} words", {"count"}),
        ("{story.title}", {"story"}),
        ("{counts[0]}", {"counts"}),
        ("Use {{braces}} like this", set()),
        ("A lone { brace", None),
        ("A lone } brace", None),
    ],
)
def test_the_fields_a_string_fills_in(text, fields):
    assert translation.format_fields(text) == fields


def test_the_names_of_languages_are_in_the_language_itself():
    pytest.importorskip("wx")

    assert translation.language_name("en") == "English"
    assert translation.language_name("fr") == "Français"
    assert translation.language_name("de") == "Deutsch"
    assert translation.language_name("qq") == "qq"
