"""The two commands for translators: ``ficary --make-translation CODE`` makes or refreshes a language file, and ``ficary --check-translation CODE`` (or a file's path) says what in it needs fixing.

The check reads the file the way Ficary does (ficary/translation.py) and compares it with the program's template, so it reports what a person using the translation would meet: strings left in English because their translation would break, fuzzy strings that aren't used until reviewed, Alt letters lost or doubled, and two labels on one screen given the same Alt letter. For that last one it builds the real windows, hidden, first in English and then in the translation, and walks them (ficary/alt_letters.py), so it sees the labels as they are and can say which clashes English has too.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import alt_letters
from . import translation

# The plural rules of common languages, as the gettext manual gives them, for a new language file. A language not here gets the English rule, and the file says to check it (Poedit knows every language's).
PLURAL_FORMS = {
    # One form.
    "ja": "nplurals=1; plural=0;",
    "ko": "nplurals=1; plural=0;",
    "vi": "nplurals=1; plural=0;",
    "th": "nplurals=1; plural=0;",
    "zh": "nplurals=1; plural=0;",
    "id": "nplurals=1; plural=0;",
    # Two forms, the singular for one only.
    "de": "nplurals=2; plural=(n != 1);",
    "nl": "nplurals=2; plural=(n != 1);",
    "sv": "nplurals=2; plural=(n != 1);",
    "da": "nplurals=2; plural=(n != 1);",
    "nb": "nplurals=2; plural=(n != 1);",
    "nn": "nplurals=2; plural=(n != 1);",
    "fi": "nplurals=2; plural=(n != 1);",
    "et": "nplurals=2; plural=(n != 1);",
    "el": "nplurals=2; plural=(n != 1);",
    "it": "nplurals=2; plural=(n != 1);",
    "es": "nplurals=2; plural=(n != 1);",
    "pt": "nplurals=2; plural=(n != 1);",
    "ca": "nplurals=2; plural=(n != 1);",
    "hu": "nplurals=2; plural=(n != 1);",
    "bg": "nplurals=2; plural=(n != 1);",
    "he": "nplurals=2; plural=(n != 1);",
    "eo": "nplurals=2; plural=(n != 1);",
    # Two forms, the singular for zero and one.
    "fr": "nplurals=2; plural=(n > 1);",
    "pt_BR": "nplurals=2; plural=(n > 1);",
    # Three forms or more.
    "lv": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n != 0 ? 1 : 2);",
    "lt": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "ro": "nplurals=3; plural=(n==1 ? 0 : (n==0 || (n%100 > 0 && n%100 < 20)) ? 1 : 2);",
    "ru": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "uk": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "be": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "sr": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "hr": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "cs": "nplurals=3; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2;",
    "sk": "nplurals=3; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2;",
    "pl": "nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "sl": "nplurals=4; plural=(n%100==1 ? 0 : n%100==2 ? 1 : n%100==3 || n%100==4 ? 2 : 3);",
    "ar": "nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);",
}

ENGLISH_PLURAL_FORMS = "nplurals=2; plural=(n != 1);"

# Exit statuses: nothing to fix, something to fix, no file to check.
EXIT_FINE = 0
EXIT_NEEDS_FIXING = 1
EXIT_NO_FILE = 2


def plural_forms_for(code: str) -> str | None:
    """The plural rule for ``code`` from :data:`PLURAL_FORMS` (pt_BR's own, else pt's), or None when it isn't there."""
    for candidate in translation.candidates(code):
        if candidate in PLURAL_FORMS:
            return PLURAL_FORMS[candidate]
    return None


def _plural_count(plural_forms: str) -> int | None:
    """The nplurals of a Plural-Forms line, or None when it has none."""
    import re

    match = re.search(r"nplurals\s*=\s*(\d+)", plural_forms)
    return int(match.group(1)) if match else None


def _quoted(text: str, limit: int = 70) -> str:
    """``text`` in quotes for a report line, cut short when long, with line breaks shown as \\n."""
    shown = text.replace("\n", "\\n")
    if len(shown) > limit:
        shown = shown[: limit - 3] + "..."
    return f'"{shown}"'


@dataclass
class Report:
    """What the check found, in the groups it is told in."""

    path: Path
    translated: int = 0
    total: int = 0
    needs_fixing: list[str] = field(default_factory=list)
    worth_a_look: list[str] = field(default_factory=list)
    not_used_until_reviewed: list[str] = field(default_factory=list)
    missing_from_file: int = 0
    unused_in_file: int = 0
    clashes_checked: str | None = None

    @property
    def exit_status(self) -> int:
        return EXIT_NEEDS_FIXING if self.needs_fixing else EXIT_FINE


def _string_problems(entry) -> tuple[list[str], list[str]]:
    """(needs fixing, worth a look) for one entry of the file."""
    needs_fixing = []
    worth_a_look = []
    where = f"Line {entry.linenum}, {_quoted(entry.msgid)}"
    for problem in translation.entry_problems(entry):
        if problem.breaks:
            needs_fixing.append(f"{where}: {problem.message}. It shows in English until that's fixed.")
        else:
            worth_a_look.append(f"{where}: {problem.message}.")
    if entry.msgid_plural:
        translated_forms = [text for _index, text in sorted(entry.msgstr_plural.items()) if text]
    else:
        translated_forms = [entry.msgstr] if entry.msgstr else []
    original_count = len(alt_letters.alt_letters(entry.msgid))
    for text in translated_forms:
        count = len(alt_letters.alt_letters(text))
        if original_count == 1 and count == 0:
            needs_fixing.append(f"{where}: the translation {_quoted(text)} has no Alt letter. Put & before the letter Alt should press, as the English has.")
        elif count > 1:
            needs_fixing.append(f"{where}: the translation {_quoted(text)} has {count} Alt letters, and only one can work. Keep one &, and write && for an ampersand.")
        elif original_count == 0 and count == 1:
            worth_a_look.append(f"{where}: the translation {_quoted(text)} has an Alt letter where the English has none. If the & is meant to show, write &&.")
    return needs_fixing, worth_a_look


def check_strings(po_file, template, report: Report) -> None:
    """Fill ``report`` with what is wrong with each string of ``po_file``, compared with the program's ``template``."""
    template_keys = {entry.msgid_with_context for entry in template if not entry.obsolete}
    file_keys = set()
    plural_count = _plural_count(po_file.metadata.get("Plural-Forms", ""))
    for entry in po_file:
        if entry.obsolete:
            continue
        file_keys.add(entry.msgid_with_context)
        if entry.msgid_with_context not in template_keys:
            continue
        if entry.fuzzy and (entry.msgstr or any(entry.msgstr_plural.values())):
            report.not_used_until_reviewed.append(f"Line {entry.linenum}, {_quoted(entry.msgid)}: marked fuzzy, so Ficary shows it in English until the fuzzy mark is taken off.")
            continue
        if not entry.translated():
            continue
        report.translated += 1
        needs_fixing, worth_a_look = _string_problems(entry)
        report.needs_fixing.extend(needs_fixing)
        report.worth_a_look.extend(worth_a_look)
        if entry.msgid_plural and plural_count is not None and len(entry.msgstr_plural) != plural_count:
            report.needs_fixing.append(f"Line {entry.linenum}, {_quoted(entry.msgid)}: it has {len(entry.msgstr_plural)} plural forms where the file's Plural-Forms line says {plural_count}.")
    report.total = len(template_keys)
    report.missing_from_file = len(template_keys - file_keys)
    report.unused_in_file = len(file_keys - template_keys)


def check_header(po_file, path: Path, report: Report) -> None:
    """Fill ``report`` with what is wrong in the file's header: a Plural-Forms line gettext can't read, or a Language that isn't the file's name."""
    plural_forms = po_file.metadata.get("Plural-Forms", "").strip()
    if plural_forms:
        problem = translation._plural_forms_problem(plural_forms)
        if problem:
            report.needs_fixing.append(f"The Plural-Forms line in the header can't be used: {problem}. Words that depend on a number follow the English rule until it's fixed.")
    file_code = translation.normalize_code(path.stem)
    declared = translation.normalize_code(po_file.metadata.get("Language", ""))
    if file_code and declared and declared != file_code:
        report.worth_a_look.append(f"The header says Language: {po_file.metadata.get('Language')}, but Ficary goes by the file's name, {path.name}, and treats it as {file_code}.")


def check_alt_letter_clashes(path: Path, report: Report) -> None:
    """Build the windows in English and in the translation at ``path``, and add to ``report`` every pair of labels on one screen that share an Alt letter, saying which ones English has too."""
    english, translated, reason = _clashes_in_windows(path)
    if reason:
        report.clashes_checked = f"Alt letters weren't checked against each other: {reason}."
        return
    english_keys = [clash.keys for clash in english]
    for clash in translated:
        letter = clash.letter.upper()
        shared = any(clash.keys <= keys for keys in english_keys)
        if clash.screen.endswith(alt_letters.AGAINST_MENU_BAR_SUFFIX):
            # The first label is the tab's control, the rest the menu titles it shares the letter with.
            tab = clash.screen.removesuffix(alt_letters.AGAINST_MENU_BAR_SUFFIX)
            menus = " and ".join(_quoted(label.text, 30) for label in clash.labels[1:])
            line = f"On {tab}, Alt+{letter} is the letter of the menu {menus}, but {_quoted(clash.labels[0].text, 50)} has it too, so there it presses that instead of opening the menu."
        else:
            labels = " and ".join(_quoted(label.text, 50) for label in clash.labels)
            line = f"On {clash.screen}, Alt+{letter} is in {labels}."
        if shared:
            report.worth_a_look.append(line + " English has this clash too.")
        else:
            report.needs_fixing.append(line)
    report.clashes_checked = "Alt letters were checked against each other on the main window, its menus, the Add Story window and Preferences."


def _clashes_in_windows(path: Path):
    """(English's clashes, the translation's clashes, None), or ([], [], why) when the windows can't be built here."""
    try:
        import wx
    except ImportError:
        return [], [], "wxPython isn't installed"
    if not wx.App.IsDisplayAvailable():
        return [], [], "there's no screen to build the windows on"
    from . import portable

    # Kept in a name for as long as the windows are built: an app nobody holds is destroyed.
    app = wx.GetApp() or wx.App(False)
    saved_root = portable._cached_root
    saved_language = (translation._state.translations, translation._state.code, translation._state.warnings)
    data_folder = Path(tempfile.mkdtemp(prefix="ficary-check-"))
    try:
        # A data folder of its own, so the windows open on an empty library and watchlist, as on a first start. A built Ficary keeps its settings there too; one installed with pip keeps them where the system says, and the windows read them but start nothing.
        portable._cached_root = data_folder
        translation.use_english()
        english = _clashes_in_current_language()
        translation.use_file(path)
        translated = _clashes_in_current_language()
    finally:
        translation._state.translations, translation._state.code, translation._state.warnings = saved_language
        portable._cached_root = saved_root
        shutil.rmtree(data_folder, ignore_errors=True)
    return english, translated, None


def _clashes_in_current_language() -> list[alt_letters.Clash]:
    """Build the main window and Preferences, hidden, in the language in use, and return the clashes on every screen."""
    import wx

    from . import gui
    from .preferences import PreferencesDialog

    frame = gui.MainFrame(quiet=True)
    try:
        screens = alt_letters.main_window_screens(frame)
        dialog = PreferencesDialog(frame, frame.prefs, frame)
        try:
            screens.extend(alt_letters.preferences_screens(dialog))
        finally:
            dialog.Destroy()
    finally:
        frame.stop_timers()
        frame.Destroy()
        # wx deletes a window it was told to destroy at its next idle time, and nothing here runs an event loop to have one, so it gets that time now. Left alive, the windows outlived the program, and on Windows wx printed an error under the report when it found the tab controls' windows still there: 'UnregisterClass' failed with error 0x00000584 (Class still has open windows.).
        wx.Yield()
    found = []
    for screen in screens:
        found.extend(alt_letters.clashes(screen))
    return found


def find_language_file(target: str) -> Path | None:
    """The file ``target`` names: a path to one, or a language code looked up as Ficary looks it up (a translator's file first)."""
    as_path = Path(target)
    if as_path.suffix.lower() == translation.LANGUAGE_FILE_SUFFIX or len(as_path.parts) > 1:
        return as_path if as_path.is_file() else None
    code = translation.normalize_code(target)
    if code is None:
        return None
    return translation.available_languages().get(code)


def check(target: str, *, alt_letter_clashes: bool = True) -> tuple[Report | None, str]:
    """Check the language file ``target`` names. Returns the report, or None and why there is none."""
    path = find_language_file(target)
    if path is None:
        code = translation.normalize_code(target)
        if code:
            return None, f"There's no language file for {code}. Translators' files go in {translation.user_folder()}, and ficary --make-translation {code} makes one there."
        return None, f"There's no language file at {target}."
    import polib

    try:
        po_file = translation.read_language_file(path)
    except translation.LanguageFileError as problem:
        return None, f"Ficary can't read {path}: {problem}."
    template = polib.pofile(str(translation.template_path()), encoding="utf-8")
    report = Report(path)
    check_header(po_file, path, report)
    check_strings(po_file, template, report)
    if not alt_letter_clashes:
        pass
    elif report.translated == 0:
        report.clashes_checked = "Alt letters weren't checked against each other, as nothing is translated yet."
    else:
        check_alt_letter_clashes(path, report)
    return report, ""


def report_text(report: Report) -> str:
    """The report as lines for a terminal, read top to bottom, one problem a line."""
    from . import __version__

    code = translation.normalize_code(report.path.stem) or report.path.stem
    lines = [f"Checking {report.path} against Ficary {__version__}."]
    percent = round(100 * report.translated / report.total) if report.total else 100
    untranslated = report.total - report.translated
    if untranslated == 1:
        lines.append(f"{report.translated} of {report.total} strings translated ({percent}%). The other one shows in English for now.")
    elif untranslated:
        lines.append(f"{report.translated} of {report.total} strings translated ({percent}%). The other {untranslated} show in English for now.")
    else:
        lines.append(f"All {report.total} strings translated.")

    for title, items in (
        ("Needs fixing", report.needs_fixing),
        ("Worth a look", report.worth_a_look),
        ("Not used until reviewed", report.not_used_until_reviewed),
    ):
        if items:
            lines.append("")
            lines.append(f"{title} ({len(items)}):")
            lines.extend(f"  {item}" for item in items)

    lines.append("")
    if report.missing_from_file == 1:
        lines.append(f"This version has 1 string your file doesn't. ficary --make-translation {code} adds it.")
    elif report.missing_from_file:
        lines.append(f"This version has {report.missing_from_file} strings your file doesn't. ficary --make-translation {code} adds them.")
    if report.unused_in_file == 1:
        lines.append(f"Your file has 1 string this version doesn't use. ficary --make-translation {code} marks it as no longer used and keeps it at the end.")
    elif report.unused_in_file:
        lines.append(f"Your file has {report.unused_in_file} strings this version doesn't use. ficary --make-translation {code} marks them as no longer used and keeps them at the end.")
    if report.clashes_checked:
        lines.append(report.clashes_checked)
    if not report.needs_fixing:
        lines.append("Nothing needs fixing.")
    return "\n".join(lines)


def make_translation(target: str) -> tuple[Path | None, str]:
    """Make the language file for ``target`` (a code) in the translators' folder from the program's template, or bring an existing one up to date with it, keeping every translation. Returns the file and what was done, or None and why not."""
    import polib

    code = translation.normalize_code(target)
    if code is None:
        return None, f"{target} isn't a language code. Use one like fr, de or pt_BR."
    if code == translation.ENGLISH:
        return None, "English is what Ficary is written in, so it needs no language file. For British or another English, use en_GB and so on."
    template = polib.pofile(str(translation.template_path()), encoding="utf-8")
    folder = translation.user_folder()
    path = folder / f"{code}{translation.LANGUAGE_FILE_SUFFIX}"
    if path.exists():
        try:
            po_file = translation.read_language_file(path)
        except translation.LanguageFileError as problem:
            return None, f"Ficary can't read {path}, so it left it as it is: {problem}."
        backup = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup)
        before = {entry.msgid_with_context for entry in po_file if not entry.obsolete}
        po_file.merge(template)
        _pad_plural_forms(po_file)
        po_file.save(str(path))
        after = {entry.msgid_with_context for entry in po_file if not entry.obsolete}
        added = len(after - before)
        retired = len(before - after)
        return path, f"Brought {path} up to date with Ficary's strings: {added} added, {retired} no longer used (kept at the end, marked #~). Your old copy is {backup.name}."
    folder.mkdir(parents=True, exist_ok=True)
    po_file = polib.POFile(wrapwidth=78)
    name = translation.language_name(code)
    plural_forms = plural_forms_for(code)
    po_file.header = f"Ficary in {name} ({code}).\nMade from Ficary's template by ficary --make-translation {code}."
    if plural_forms is None:
        po_file.header += "\nThe Plural-Forms line below is English's rule: check it is right for this language (Poedit knows every language's)."
        plural_forms = ENGLISH_PLURAL_FORMS
    po_file.metadata = {
        "Project-Id-Version": "Ficary",
        "Report-Msgid-Bugs-To": "https://github.com/matalvernaz/ficary/issues",
        "Last-Translator": "",
        "Language-Team": "",
        "Language": code,
        "MIME-Version": "1.0",
        "Content-Type": "text/plain; charset=UTF-8",
        "Content-Transfer-Encoding": "8bit",
        "Plural-Forms": plural_forms,
    }
    for template_entry in template:
        entry = polib.POEntry(
            msgid=template_entry.msgid,
            msgctxt=template_entry.msgctxt,
            occurrences=list(template_entry.occurrences),
            comment=template_entry.comment,
            flags=list(template_entry.flags),
        )
        if template_entry.msgid_plural:
            entry.msgid_plural = template_entry.msgid_plural
            entry.msgstr_plural = {0: ""}
        po_file.append(entry)
    _pad_plural_forms(po_file)
    po_file.save(str(path))
    return path, f"Made {path} with {len(template)} strings to translate. Open it in Poedit or any text editor that saves UTF-8."


def _pad_plural_forms(po_file) -> None:
    """Give every plural entry as many forms as the file's Plural-Forms line asks for, so each has a place to be translated."""
    count = _plural_count(po_file.metadata.get("Plural-Forms", "")) or 2
    for entry in po_file:
        if entry.msgid_plural and not entry.obsolete:
            for index in range(count):
                entry.msgstr_plural.setdefault(index, "")
