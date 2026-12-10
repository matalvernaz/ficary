"""What Find remembers between searches and between runs of Ficary: the options last chosen, which way F3 goes and whether it wraps round past the ends of a story, and the last ten things searched for. Shared by every Find in Ficary, as Paperback's Find shares one history.

Matt approved both being remembered (2026-12-09): Paperback remembers its three options and ten searches, and the direction and Wrap around are his own additions from Notepad's dialog, which start as down with wrapping on.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from .prefs import (
    KEY_FIND_HISTORY,
    KEY_FIND_MATCH_CASE,
    KEY_FIND_REGULAR_EXPRESSION,
    KEY_FIND_UP,
    KEY_FIND_WHOLE_WORD,
    KEY_FIND_WRAP,
)
from .text_find import FindOptions

HISTORY_LENGTH = 10
"""How many searches the Find what box remembers, as many as Paperback's."""


@dataclass(frozen=True)
class FindSettings:
    """The choices in a Find dialog besides the text: the three options, whether F3 goes up (else down), and whether it wraps round."""

    options: FindOptions = field(default_factory=FindOptions)
    up: bool = False
    wrap: bool = True


def load_find_settings(prefs) -> FindSettings:
    """The choices last made in a Find dialog, or the defaults before there were any."""
    options = FindOptions(
        match_case=prefs.get_bool(KEY_FIND_MATCH_CASE),
        whole_word=prefs.get_bool(KEY_FIND_WHOLE_WORD),
        regular_expression=prefs.get_bool(KEY_FIND_REGULAR_EXPRESSION),
    )
    return FindSettings(options=options, up=prefs.get_bool(KEY_FIND_UP), wrap=prefs.get_bool(KEY_FIND_WRAP))


def save_find_settings(prefs, settings: FindSettings) -> None:
    """Remember the choices made in a Find dialog for the next search, this run of Ficary and the next."""
    prefs.set_bool(KEY_FIND_MATCH_CASE, settings.options.match_case)
    prefs.set_bool(KEY_FIND_WHOLE_WORD, settings.options.whole_word)
    prefs.set_bool(KEY_FIND_REGULAR_EXPRESSION, settings.options.regular_expression)
    prefs.set_bool(KEY_FIND_UP, settings.up)
    prefs.set_bool(KEY_FIND_WRAP, settings.wrap)


def load_find_history(prefs) -> list[str]:
    """The things last searched for, newest first. A history that can't be read (hand-edited settings, say) is no history rather than an error."""
    stored = prefs.get(KEY_FIND_HISTORY) or ""
    try:
        history = json.loads(stored)
    except ValueError:
        return []
    if not isinstance(history, list):
        return []
    return [entry for entry in history if isinstance(entry, str) and entry][:HISTORY_LENGTH]


def remember_search(prefs, query: str) -> list[str]:
    """Put ``query`` at the top of the history, taking it out from further down if it was there, and keep the newest ten. Returns the history as it now is."""
    history = [entry for entry in load_find_history(prefs) if entry != query]
    history.insert(0, query)
    history = history[:HISTORY_LENGTH]
    prefs.set(KEY_FIND_HISTORY, json.dumps(history))
    return history
