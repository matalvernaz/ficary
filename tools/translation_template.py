"""Make ficary/locale/ficary.pot, the template every language file is made from, out of the strings the code wraps for translation.

Every string in ``_()``, ``N_()``, ``ngettext()``, ``pgettext()`` and ``npgettext()`` goes in, with where it is used, the ``# Translators:`` comment written above it, and a ``python-brace-format`` flag when it has ``{fields}``, which tells Poedit to check a translation keeps them. The same reading also catches the mistakes that would show English, or nothing, to someone using a translation:

* a translation asked for at import time (in a module-level constant, a class body or a default argument), before the language is chosen;
* ``_`` reused as a variable in a module that imports it, which hides it inside that function;
* an f-string, a joined string or a call where a string should be, which gives a translator nothing to translate;
* ``{}``, a field with no name, which a translator can't move.

Usage: ``python tools/translation_template.py`` writes the template; ``--check`` writes nothing and exits 1 when the template is out of date or the code has one of those mistakes (tests/test_translation_template.py runs it).

Written for this project rather than taking xgettext or Babel: neither is installed here or on the build machines, and neither catches the mistakes above.
"""

from __future__ import annotations

import argparse
import ast
import io
import string
import sys
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_FOLDER = REPOSITORY_ROOT / "ficary"
TEMPLATE_PATH = PACKAGE_FOLDER / "locale" / "ficary.pot"

# The translation functions, and which of their arguments are the context, the string and the plural.
KEYWORDS = {
    "_": {"message": 0},
    "N_": {"message": 0},
    "ngettext": {"message": 0, "plural": 1},
    "pgettext": {"context": 0, "message": 1},
    "npgettext": {"context": 0, "message": 1, "plural": 2},
}

# The comment that starts a note for translators, as xgettext's --add-comments=Translators: reads it.
TRANSLATORS_TAG = "Translators:"

# The template's own header lines. No creation date: the template would change every time it is made, and the test that checks it is current would always fail.
HEADER_COMMENT = "Ficary's own words, for translating into another language.\nMade by tools/translation_template.py from the code; don't edit it by hand.\nTRANSLATING.md says how to make a language file from it."
METADATA = {
    "Project-Id-Version": "Ficary",
    "Report-Msgid-Bugs-To": "https://github.com/matalvernaz/ficary/issues",
    "Language": "",
    "MIME-Version": "1.0",
    "Content-Type": "text/plain; charset=UTF-8",
    "Content-Transfer-Encoding": "8bit",
    "Plural-Forms": "nplurals=INTEGER; plural=EXPRESSION;",
}

BRACE_FORMAT_FLAG = "python-brace-format"


@dataclass
class Message:
    """One string to translate, with every place it is used."""

    message: str
    context: str | None = None
    plural: str | None = None
    places: list[tuple[str, int]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class Reading:
    """What reading the code found: the strings, in order of first use, and the mistakes."""

    messages: list[Message] = field(default_factory=list)
    mistakes: list[str] = field(default_factory=list)


def _comments_by_line(source: str) -> dict[int, str]:
    """Each line's comment text, without its "#", for lines that hold only a comment."""
    comments: dict[int, str] = {}
    code_lines: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            comments[token.start[0]] = token.string[1:].strip()
        elif token.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER):
            code_lines.add(token.start[0])
    return {line: text for line, text in comments.items() if line not in code_lines}


def _translators_note(comments: dict[int, str], line: int) -> str | None:
    """The ``# Translators:`` note in the comment lines right above ``line``, joined into one, or None."""
    above = line - 1
    block: list[str] = []
    while above in comments:
        block.insert(0, comments[above])
        above -= 1
    for start, text in enumerate(block):
        if text.startswith(TRANSLATORS_TAG):
            first = text[len(TRANSLATORS_TAG):].strip()
            rest = block[start + 1:]
            return " ".join([first] + rest).strip()
    return None


def _imports_translation(tree: ast.Module) -> bool:
    """Whether the module imports ``_`` from ficary.translation."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.endswith("translation"):
            if any(alias.name == "_" and alias.asname in (None, "_") for alias in node.names):
                return True
    return False


def _rebinds_underscore(tree: ast.Module) -> list[int]:
    """The lines where a function in the module makes ``_`` a variable of its own, which hides the translation function there. A comprehension's ``_`` is its own and hides nothing."""
    lines: list[int] = []
    for node in ast.walk(tree):
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            targets = [node.target]
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            targets = [node.target]
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            targets = [item.optional_vars for item in node.items if item.optional_vars is not None]
        elif isinstance(node, ast.ExceptHandler) and node.name == "_":
            lines.append(node.lineno)
        elif isinstance(node, ast.arg) and node.arg == "_":
            lines.append(node.lineno)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.asname == "_" and alias.name != "_":
                    lines.append(node.lineno)
        for target in targets:
            for part in ast.walk(target):
                if isinstance(part, ast.Name) and part.id == "_":
                    lines.append(part.lineno)
    return sorted(lines)


def _calls_at_import_time(tree: ast.Module) -> list[ast.Call]:
    """Translation calls that run when the module is imported: outside every function body (module level, class bodies, default arguments, decorators). ``N_`` is meant for exactly those places, so it is left out."""
    found: list[ast.Call] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Defaults, decorators and annotations run at import time; the body doesn't.
            for part in node.decorator_list + node.args.defaults + [default for default in node.args.kw_defaults if default is not None]:
                visit(part)
            return
        if isinstance(node, ast.Lambda):
            for part in node.args.defaults + [default for default in node.args.kw_defaults if default is not None]:
                visit(part)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in KEYWORDS and node.func.id != "N_":
            found.append(node)
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return found


def _text_argument(call: ast.Call, position: int) -> str | None:
    """The string literal at ``position`` in ``call``, or None when that argument is anything else."""
    if position >= len(call.args):
        return None
    argument = call.args[position]
    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
        return argument.value
    return None


def _deferred(call: ast.Call) -> bool:
    """Whether ``call`` is ``_(name)``: translating a string kept in a constant with N_(), which is listed where the constant is."""
    return (
        isinstance(call.func, ast.Name)
        and call.func.id == "_"
        and len(call.args) == 1
        and isinstance(call.args[0], (ast.Name, ast.Attribute, ast.Subscript))
    )


def read_module(path: Path, relative: str, reading: Reading, found: dict[tuple[str | None, str], Message]) -> None:
    """Add the strings and mistakes in the module at ``path`` to ``reading``."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=relative)
    comments = _comments_by_line(source)

    if _imports_translation(tree):
        for line in _rebinds_underscore(tree):
            reading.mistakes.append(f"{relative}:{line}: _ is used as a variable here, which hides the translation function _ in this function; use another name")
    for call in _calls_at_import_time(tree):
        reading.mistakes.append(f"{relative}:{call.lineno}: {call.func.id}() runs when the module is imported, before the language is chosen; keep the English with N_() and translate it with _() where it is shown")

    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in KEYWORDS]
    calls.sort(key=lambda call: (call.lineno, call.col_offset))
    for call in calls:
        keyword = call.func.id
        positions = KEYWORDS[keyword]
        if _deferred(call):
            continue
        values = {role: _text_argument(call, position) for role, position in positions.items()}
        if any(value is None for value in values.values()):
            reading.mistakes.append(f"{relative}:{call.lineno}: {keyword}() needs plain string literals (no f-string, + or call), or a translator gets nothing to translate")
            continue
        message_text = values["message"]
        if not message_text:
            reading.mistakes.append(f"{relative}:{call.lineno}: {keyword}() of an empty string")
            continue
        for text in (message_text, values.get("plural")):
            if text and _has_unnamed_field(text):
                reading.mistakes.append(f"{relative}:{call.lineno}: {{}} with no name in {text!r}; name the field, as a translator may need to move it")
        key = (values.get("context"), message_text)
        message = found.get(key)
        if message is None:
            message = Message(message_text, values.get("context"), values.get("plural"))
            found[key] = message
            reading.messages.append(message)
        elif message.plural != values.get("plural"):
            reading.mistakes.append(f"{relative}:{call.lineno}: {message_text!r} is used both with and without a plural, or with two plurals; gettext can only hold one")
        message.places.append((relative, call.lineno))
        note = _translators_note(comments, call.lineno)
        if note and note not in message.notes:
            message.notes.append(note)


def _has_unnamed_field(text: str) -> bool:
    """Whether ``text`` has a ``{}`` field, which str.format fills in by position."""
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError:
        return False
    return any(field_name == "" for _literal, field_name, _spec, _conversion in parsed)


def read_package(package_folder: Path = PACKAGE_FOLDER) -> Reading:
    """Read every module of the package, in a fixed order so the template comes out the same each time."""
    reading = Reading()
    found: dict[tuple[str | None, str], Message] = {}
    root = package_folder.parent
    for path in sorted(package_folder.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        read_module(path, relative, reading, found)
    return reading


def has_fields(text: str) -> bool:
    """Whether ``text`` has ``{fields}`` str.format would fill in."""
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError:
        return False
    return any(field_name is not None for _literal, field_name, _spec, _conversion in parsed)


def template_text(reading: Reading) -> str:
    """The template's text for what ``reading`` found."""
    import polib

    template = polib.POFile(wrapwidth=78)
    template.header = HEADER_COMMENT
    template.metadata = dict(METADATA)
    template.metadata_is_fuzzy = ["fuzzy"]
    for message in reading.messages:
        entry = polib.POEntry(
            msgid=message.message,
            msgctxt=message.context,
            occurrences=list(message.places),
            comment="\n".join(message.notes),
        )
        if message.plural is not None:
            entry.msgid_plural = message.plural
            entry.msgstr_plural = {0: "", 1: ""}
        else:
            entry.msgstr = ""
        if has_fields(message.message) or (message.plural and has_fields(message.plural)):
            entry.flags.append(BRACE_FORMAT_FLAG)
        template.append(entry)
    return str(template) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Write the template, or with --check only say whether it is current and the code is free of mistakes."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 when the template is out of date or the code has a translation mistake")
    arguments = parser.parse_args(argv)

    reading = read_package()
    for mistake in reading.mistakes:
        print(mistake, file=sys.stderr)
    text = template_text(reading)
    current = TEMPLATE_PATH.read_text(encoding="utf-8") if TEMPLATE_PATH.exists() else None

    if arguments.check:
        if current != text:
            print(f"{TEMPLATE_PATH.relative_to(REPOSITORY_ROOT)} is out of date: run python tools/translation_template.py", file=sys.stderr)
            return 1
        return 1 if reading.mistakes else 0

    TEMPLATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(TEMPLATE_PATH, "w", encoding="utf-8", newline="\n") as output:
        output.write(text)
    print(f"{len(reading.messages)} strings in {TEMPLATE_PATH.relative_to(REPOSITORY_ROOT)}")
    return 1 if reading.mistakes else 0


if __name__ == "__main__":
    sys.exit(main())
