"""Which language Ficary's own words are shown in, and the words themselves.

Ficary's words are written in English in the code, each one wrapped in ``_()`` (or ``ngettext()`` when it depends on a number, ``pgettext()`` when the same English means two things). A language is one gettext .po file named for its code (``fr.po``, ``pt_BR.po``), the format NVDA add-ons and most open-source programs use, so translators can work in Poedit or any text editor. Nothing has to be compiled: the file is read when Ficary starts.

Language files come from two folders. The program's own are in the ``locale`` folder inside the package; a translator's are in the ``languages`` folder of Ficary's settings folder (beside ficary.exe on Windows), which no update touches and which wins over a program file of the same code, so a translator can try a better version of a language Ficary already has.

A translation that would break Ficary never gets the chance: a string whose translation asks for a ``{field}`` the program doesn't fill in, or whose braces don't parse, is left in English, and the status pane says how many were. ``ficary --check-translation`` lists them (ficary.translation_check).

English is the language the code is written in, so choosing it, or a language with no file, loads nothing at all.
"""

from __future__ import annotations

import gettext
import io
import logging
import os
import re
import string
import sys
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# The language the code is written in.
ENGLISH = "en"

# The setting's value for "use the computer's language".
COMPUTER_LANGUAGE = ""

LANGUAGE_FILE_SUFFIX = ".po"
TEMPLATE_FILE_NAME = "ficary.pot"

# The folder, inside Ficary's settings folder, for a translator's own language files.
USER_FOLDER_NAME = "languages"

# The environment variables gettext reads for the language, most important first (Linux and other Unix systems).
_LANGUAGE_VARIABLES = ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")

# Locale names that mean "no particular language".
_NO_LANGUAGE_NAMES = {"c", "posix"}

# A language code: two or three letters, then optionally a four-letter script and a two-letter or three-digit region, separated by "_" or "-" (fr, pt_BR, zh_Hans_CN, es_419).
_CODE_PATTERN = re.compile(r"^([A-Za-z]{2,3})(?:[_-]([A-Za-z]{4}))?(?:[_-]([A-Za-z]{2}|[0-9]{3}))?$")

# What a .po file must declare for Python's gettext to read the compiled catalog as text.
_COMPILED_CONTENT_TYPE = "text/plain; charset=UTF-8"

# gettext's own default plural rule, used when a file's rule can't be read.
_DEFAULT_PLURAL_FORMS = "nplurals=2; plural=(n != 1);"


def N_(message: str) -> str:
    """Mark ``message`` for translation without translating it now.

    For words kept in a module-level constant: the language is only chosen when the window opens, after every module is imported, so the constant holds the English and the code translates it with ``_()`` where it is shown.
    """
    return message


class _State:
    """The language in use, and what was wrong with its file."""

    def __init__(self):
        self.translations: gettext.NullTranslations = gettext.NullTranslations()
        self.code = ENGLISH
        self.warnings: list[str] = []


_state = _State()


def _(message: str) -> str:
    """``message`` in the language in use."""
    return _state.translations.gettext(message)


def ngettext(singular: str, plural: str, count: int) -> str:
    """The singular or plural wording for ``count``, in the language in use, which may have more than two forms."""
    return _state.translations.ngettext(singular, plural, count)


def pgettext(context: str, message: str) -> str:
    """``message`` in the language in use, where ``context`` tells apart two uses of the same English."""
    return _state.translations.pgettext(context, message)


def npgettext(context: str, singular: str, plural: str, count: int) -> str:
    """:func:`ngettext` with a ``context``, as :func:`pgettext` has."""
    return _state.translations.npgettext(context, singular, plural, count)


def current_language() -> str:
    """The code of the language in use, ``en`` for English."""
    return _state.code


def warnings_at_start() -> list[str]:
    """What was wrong with the language file when it was loaded, for the main window to show in its status pane."""
    return list(_state.warnings)


def use_english() -> None:
    """Show everything in English, the words as the code has them."""
    _state.translations = gettext.NullTranslations()
    _state.code = ENGLISH
    _state.warnings = []


# ── Language codes ────────────────────────────────────────────────


def normalize_code(text: str) -> str | None:
    """``text`` as a language code in gettext's spelling (``pt-br`` is ``pt_BR``, ``zh-hans-cn`` is ``zh_Hans_CN``), or None when it is not one.

    An encoding or modifier on a locale name (``fr_FR.UTF-8``, ``de_DE@euro``) is dropped, since it says nothing about the words.
    """
    if not text:
        return None
    name = text.strip()
    name = name.split(".", 1)[0]
    name = name.split("@", 1)[0]
    match = _CODE_PATTERN.match(name)
    if match is None:
        return None
    language, script, region = match.groups()
    parts = [language.lower()]
    if script:
        parts.append(script.title())
    if region:
        parts.append(region.upper())
    return "_".join(parts)


def candidates(code: str) -> list[str]:
    """The codes to look for when ``code`` is wanted, most specific first: ``pt_BR`` then ``pt``, as gettext does."""
    parts = code.split("_")
    return ["_".join(parts[:length]) for length in range(len(parts), 0, -1)]


# ── Where language files are ─────────────────────────────────────


def program_folder() -> Path:
    """The program's own language files, and the template they are made from."""
    return Path(__file__).resolve().parent / "locale"


def user_folder() -> Path:
    """A translator's own language files: the ``languages`` folder in Ficary's settings folder."""
    from . import portable

    return portable.portable_root() / USER_FOLDER_NAME


def template_path() -> Path:
    """The template every language file is made from, with every string the program shows."""
    return program_folder() / TEMPLATE_FILE_NAME


def _language_files_in(folder: Path) -> dict[str, Path]:
    """The language files in ``folder``, by code. A file whose name is not a language code is left out."""
    found: dict[str, Path] = {}
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return found
    for entry in entries:
        if entry.suffix.lower() != LANGUAGE_FILE_SUFFIX:
            continue
        code = normalize_code(entry.stem)
        if code is None or code == ENGLISH:
            logger.debug("Not a language file name, skipped: %s", entry)
            continue
        if not entry.is_file():
            continue
        found[code] = entry
    return found


def available_languages() -> dict[str, Path]:
    """Every language with a file, by code: the program's, then a translator's, which replace the program's of the same code."""
    languages = _language_files_in(program_folder())
    languages.update(_language_files_in(user_folder()))
    return languages


# ── The computer's language ──────────────────────────────────────


def _windows_language() -> str | None:
    """The language Windows shows its own menus in, the one a person picks in Windows' settings."""
    try:
        import ctypes
        import locale

        language_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError, ImportError):
        return None
    return locale.windows_locale.get(language_id)


def _mac_language() -> str | None:
    """The first language in the Mac's preferred list, through wx, which asks the system. An app opened from the Finder has no LANG to read."""
    try:
        import wx

        language = wx.Locale.GetSystemLanguage()
        if language in (wx.LANGUAGE_DEFAULT, wx.LANGUAGE_UNKNOWN):
            return None
        return wx.Locale.GetLanguageCanonicalName(language) or None
    except Exception:
        # Any failure here only means the computer's language isn't known, and English is used.
        logger.debug("Could not ask wx for the Mac's language", exc_info=True)
        return None


def _environment_languages() -> list[str]:
    """The languages gettext's environment variables ask for, in order (LANGUAGE can hold several, separated by colons)."""
    for variable in _LANGUAGE_VARIABLES:
        value = os.environ.get(variable, "")
        if not value:
            continue
        names = value.split(":") if variable == "LANGUAGE" else [value]
        languages = []
        for name in names:
            if name.split(".", 1)[0].lower() in _NO_LANGUAGE_NAMES:
                continue
            code = normalize_code(name)
            if code:
                languages.append(code)
        if languages:
            return languages
        if variable != "LANGUAGE":
            # LC_ALL=C and the like mean no language, and gettext stops there.
            return []
    return []


def computer_languages() -> list[str]:
    """The languages the computer is set to, most wanted first; empty when it can't be told."""
    if sys.platform == "win32":
        found = normalize_code(_windows_language() or "")
        return [found] if found else []
    if sys.platform == "darwin":
        found = normalize_code(_mac_language() or "")
        if found:
            return [found]
    return _environment_languages()


# ── Choosing and loading ─────────────────────────────────────────


def resolve(setting: str, available: dict[str, Path] | None = None) -> tuple[str, Path | None]:
    """The code and file for the language setting ``setting``: the setting's language, or for the computer's language each of the computer's in turn, with fr_CA falling back to fr and anything without a file to English."""
    if available is None:
        available = available_languages()
    wanted_code = normalize_code(setting) if setting else None
    if setting and wanted_code is None:
        return ENGLISH, None
    wanted = [wanted_code] if wanted_code else computer_languages()
    for language in wanted:
        for code in candidates(language):
            # English is the code's own words; en_GB and the like can still have a file.
            if code == ENGLISH:
                return ENGLISH, None
            if code in available:
                return code, available[code]
    return ENGLISH, None


@dataclass
class EntryProblem:
    """One thing wrong with one translated string.

    ``breaks`` means the string would fail or mislead where it is shown, so it is left in English; otherwise it is shown as translated and only the check command mentions it.
    """

    message: str
    breaks: bool


def format_fields(text: str) -> set[str] | None:
    """The ``{field}`` names ``str.format`` would fill in ``text``, or None when its braces don't parse."""
    fields: set[str] = set()
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError:
        return None
    for _literal, field_name, _format_spec, _conversion in parsed:
        if field_name is None:
            continue
        # "{story.title}" and "{counts[0]}" fill in from the field before the dot or bracket.
        name = re.split(r"[.\[]", field_name, maxsplit=1)[0]
        fields.add(name)
    return fields


def _fields_problems(original: str, original_fields: set[str] | None, translated: str) -> list[EntryProblem]:
    """What is wrong with the ``{fields}`` of one translation of ``original``, whose own fields are ``original_fields``."""
    if original_fields is None:
        # The English has a brace that isn't a field, so there is nothing to compare.
        return []
    translated_fields = format_fields(translated)
    if translated_fields is None:
        return [EntryProblem(f"its braces don't make sense: {translated!r} (a brace on its own is written {{{{ or }}}})", True)]
    problems = []
    unknown = sorted(translated_fields - original_fields)
    if unknown:
        named = ", ".join("{" + name + "}" for name in unknown)
        allowed = ", ".join("{" + name + "}" for name in sorted(original_fields)) or "none"
        problems.append(EntryProblem(f"it has {named}, which Ficary doesn't fill in here (the English has {allowed})", True))
    missing = sorted(original_fields - translated_fields)
    if missing:
        named = ", ".join("{" + name + "}" for name in missing)
        problems.append(EntryProblem(f"it leaves out {named}, so that part of the English won't show", False))
    return problems


def entry_problems(entry) -> list[EntryProblem]:
    """What is wrong with the translation in ``entry`` (a polib entry): the ``{fields}`` checks. Untranslated, fuzzy and obsolete entries have none."""
    if entry.obsolete or entry.fuzzy:
        return []
    if entry.msgid_plural:
        original_fields = format_fields(entry.msgid)
        plural_fields = format_fields(entry.msgid_plural)
        if original_fields is None or plural_fields is None:
            allowed = None
        else:
            allowed = original_fields | plural_fields
        problems = []
        for _index, translated in sorted(entry.msgstr_plural.items()):
            if translated:
                problems.extend(_fields_problems(entry.msgid_plural, allowed, translated))
        # A singular may drop {count} ("One story"), so leaving a field out of one form is no problem.
        return [problem for problem in problems if problem.breaks]
    if not entry.msgstr:
        return []
    return _fields_problems(entry.msgid, format_fields(entry.msgid), entry.msgstr)


def _plural_forms_problem(plural_forms: str) -> str | None:
    """Why Python's gettext can't use the Plural-Forms line ``plural_forms``, or None when it can.

    Read the way gettext reads it (the part after the first semicolon, after "plural="), since a line it can't read stops the whole catalog loading.
    """
    expected = "it should read nplurals=N; plural=EXPRESSION;"
    parts = plural_forms.split(";")
    if len(parts) < 2 or not re.match(r"\s*nplurals\s*=\s*\d+\s*$", parts[0]):
        return expected
    pieces = parts[1].split("plural=")
    if len(pieces) < 2:
        return expected
    try:
        gettext.c2py(pieces[1])
    except (ValueError, RecursionError) as error:
        return f"its plural expression doesn't parse ({error})"
    return None


@dataclass
class LoadedLanguage:
    """A language file read and made ready, and what was wrong with it."""

    translations: gettext.GNUTranslations
    left_in_english: list[tuple[object, list[EntryProblem]]] = field(default_factory=list)
    header_problems: list[str] = field(default_factory=list)


class LanguageFileError(Exception):
    """A language file that can't be read at all."""


# The start of a line that holds a string: a keyword and its string, or a string carrying the one above on ("..."). An entry kept as no longer used has the same lines after "#~".
_STRING_KEYWORD = re.compile(r"(msgctxt|msgid_plural|msgid|msgstr(\[\d+\])?)(\s|$)")
# Such a line written right: the keyword, if any, then one string between double quotes, any quote or backslash inside it escaped.
_STRING_LINE = re.compile(r'((msgctxt|msgid_plural|msgid|msgstr(\[\d+\])?)\s+)?"([^"\\]|\\.)*"')


def _line_with_an_unclosed_string(text: str) -> int | None:
    """The number of the first line of ``text`` whose string isn't between two double quotes, or None.

    polib reads such a line anyway, taking its first and last characters for the quotes, so a translation missing its closing quote lost its last letter without a word. gettext's own tools refuse the file, and so does Ficary, saying which line.
    """
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("#~"):
            stripped = stripped[2:].strip()
        # Comments start with "#", so they are neither kind of line.
        if (stripped.startswith('"') or _STRING_KEYWORD.match(stripped)) and not _STRING_LINE.fullmatch(stripped):
            return number
    return None


def read_language_file(path: Path):
    """``path`` read as a .po file, as polib's POFile. Raises :class:`LanguageFileError` saying what is wrong, with the line when there is one."""
    import polib

    # polib reads a string that names no file as the text of one, so a missing file is stopped here.
    if not Path(path).is_file():
        raise LanguageFileError("there is no such file")
    try:
        unclosed = _line_with_an_unclosed_string(Path(path).read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError as error:
        raise LanguageFileError(f"it isn't saved as UTF-8 (byte {error.start}); save it again as UTF-8") from error
    except OSError as error:
        raise LanguageFileError(str(error)) from error
    if unclosed is not None:
        raise LanguageFileError(f'line {unclosed}: its text must be between double quotes, "like this", and a quote inside it is written \\"')
    try:
        return polib.pofile(str(path), encoding="utf-8")
    except UnicodeDecodeError as error:
        raise LanguageFileError(f"it isn't saved as UTF-8 (byte {error.start}); save it again as UTF-8") from error
    except OSError as error:
        # polib reports a syntax error as an OSError naming the line.
        raise LanguageFileError(str(error)) from error


def load_language(path: Path) -> LoadedLanguage:
    """The language file at ``path``, compiled in memory for gettext, without the strings whose translations would break.

    Fuzzy, untranslated and obsolete entries are left out as msgfmt leaves them out, so they show in English.
    """
    import polib

    po_file = read_language_file(path)
    loaded_entries = []
    left_in_english = []
    for entry in po_file.translated_entries():
        problems = entry_problems(entry)
        if any(problem.breaks for problem in problems):
            left_in_english.append((entry, problems))
            continue
        loaded_entries.append(entry)

    header_problems = []
    plural_forms = po_file.metadata.get("Plural-Forms", "").strip()
    if plural_forms:
        problem = _plural_forms_problem(plural_forms)
        if problem:
            header_problems.append(f"the Plural-Forms line can't be used: {problem}. Words that depend on a number use the English rule until it's fixed.")
            plural_forms = _DEFAULT_PLURAL_FORMS
    else:
        plural_forms = _DEFAULT_PLURAL_FORMS

    compiled = polib.POFile()
    compiled.metadata = {
        "MIME-Version": "1.0",
        "Content-Type": _COMPILED_CONTENT_TYPE,
        "Content-Transfer-Encoding": "8bit",
        "Plural-Forms": plural_forms,
    }
    for entry in loaded_entries:
        compiled.append(entry)
    translations = gettext.GNUTranslations(io.BytesIO(compiled.to_binary()))
    return LoadedLanguage(translations, left_in_english, header_problems)


def use_file(path: Path) -> LoadedLanguage:
    """Show Ficary's words from the language file at ``path``, whatever the setting says: the check command builds the windows in the translator's language this way. Raises :class:`LanguageFileError` when the file can't be read."""
    loaded = load_language(path)
    _state.translations = loaded.translations
    _state.code = normalize_code(Path(path).stem) or Path(path).stem
    _state.warnings = []
    return loaded


def use_language(setting: str) -> str:
    """Show Ficary's words in the language ``setting`` names (empty for the computer's language) and return the code in use.

    Anything wrong with the file is logged and kept for :func:`warnings_at_start`; a file that can't be read leaves Ficary in English.
    """
    use_english()
    code, path = resolve(setting)
    warnings: list[str] = []
    wanted = normalize_code(setting) if setting else None
    if wanted and code == ENGLISH and candidates(wanted)[-1] != ENGLISH:
        warnings.append(f"There is no language file for {setting} any more, so Ficary is in English. Language files go in {user_folder()}.")
    if path is not None:
        try:
            loaded = load_language(path)
        except LanguageFileError as problem:
            warnings.append(f"Ficary couldn't read the language file {path}: {problem}. It is in English until the file is fixed.")
        else:
            _state.translations = loaded.translations
            _state.code = code
            for header_problem in loaded.header_problems:
                warnings.append(f"In the language file {path}, {header_problem}")
            count = len(loaded.left_in_english)
            if count:
                if count == 1:
                    left = f"1 string is shown in English because its translation in {path} would not work."
                else:
                    left = f"{count} strings are shown in English because their translations in {path} would not work."
                warnings.append(f"{left} To see which: ficary --check-translation {code}")
    _state.warnings = warnings
    for warning in warnings:
        logger.warning("%s", warning)
    if _state.code != ENGLISH:
        logger.info("Language: %s, from %s", _state.code, path)
    return _state.code


def language_name(code: str) -> str:
    """The name of the language ``code`` in that language, as wx knows it ("Français" for fr), or the code when wx doesn't know it."""
    if code == ENGLISH:
        return "English"
    try:
        import wx

        info = wx.Locale.FindLanguageInfo(code)
    except Exception:
        # wx is missing or can't answer: the code still names the language.
        info = None
    native = getattr(info, "DescriptionNative", "") if info is not None else ""
    if not native:
        native = getattr(info, "Description", "") if info is not None else ""
    if not native:
        return code
    return native[:1].upper() + native[1:]
