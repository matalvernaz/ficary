"""The one status the library shows for a story: Complete, Abandoned or In progress.

Sites say a story's status in their own words ("Completed", "ongoing",
"In Progress", Royal Road's "Hiatus" and "Dropped"), and FanFiction.net
says nothing at all until a story is finished. Matt's rule (2026-12-17):
"If a story is complete that should be shown. If it isn't complete or
abandoned, then the status is in progress." So every story gets one of
three words, worked out here from its library-index entry, and nothing
here writes to the index or to the story's file.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Mapping, Optional

COMPLETE = "Complete"
ABANDONED = "Abandoned"
IN_PROGRESS = "In progress"

STATUSES = (COMPLETE, ABANDONED, IN_PROGRESS)
"""Every word :func:`story_status` can answer with."""

# What sites and other downloaders write for a story its author has
# given up on. Royal Road's "Dropped" is the author saying so; its
# "Hiatus", "Stub" and "Inactive" are not, and count as in progress.
_ABANDONED_WORDS = ("abandoned", "dropped", "cancelled", "canceled", "discontinued")


@dataclass(frozen=True)
class StoryStatus:
    """A story's status and, for an abandoned one, why it counts as abandoned."""

    word: str
    why: str = ""

    def __str__(self) -> str:
        if not self.why:
            return self.word
        return f"{self.word} ({self.why})"


def _day_of(text: object) -> Optional[date]:
    """The date at the start of ``text`` (YYYY-MM-DD...), or None."""
    try:
        return date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


def says_complete(status: object) -> bool:
    """Whether a status written by a site or a downloader means finished: "Complete", "Completed", "complete" and so on."""
    if not isinstance(status, str):
        return False
    return status.strip().lower().startswith("complete")


def says_abandoned(status: object) -> bool:
    """Whether a status written by a site or a downloader means the author gave the story up."""
    if not isinstance(status, str):
        return False
    return status.strip().lower() in _ABANDONED_WORDS


def has_chapters_waiting(entry: Mapping) -> bool:
    """Whether the update check found more chapters on the story's site than its file has."""
    on_site = entry.get("remote_chapter_count")
    in_file = entry.get("chapter_count")
    if type(on_site) is not int or type(in_file) is not int:
        return False
    return on_site > in_file


def story_status(entry: Mapping, *, quiet_after_days: int, today: date) -> StoryStatus:
    """The status to show for the story with this library-index entry.

    Complete comes first: a finished story is shown finished even if it was marked abandoned by hand. A story with new chapters found and not yet downloaded is in progress, as its author is writing again. Then Abandoned, for any of three reasons: Ficary marked it, so update checks skip it; the story's own status says so; or it hasn't updated on its site in more than ``quiet_after_days`` days (Preferences, "Show unfinished stories as abandoned after"; 0 turns that last one off). A story abandoned only for being quiet is still checked for new chapters, and shows as in progress again once a new chapter is saved, since that moves its updated date. Everything else is in progress, including a status nobody recognises and no status at all.
    """
    status = entry.get("status")
    if says_complete(status):
        return StoryStatus(COMPLETE)

    # The update check found chapters the file doesn't have yet: the
    # author is writing again, whatever the file's date or a mark says.
    # An update downloads them even for a marked story (refresh.py).
    if has_chapters_waiting(entry):
        return StoryStatus(IN_PROGRESS)

    marked_at = entry.get("abandoned_at")
    if marked_at:
        marked_on = _day_of(marked_at)
        if marked_on is None:
            return StoryStatus(ABANDONED, "marked, so update checks skip it")
        return StoryStatus(ABANDONED, f"marked {marked_on.isoformat()}, so update checks skip it")

    if says_abandoned(status):
        return StoryStatus(ABANDONED, "the story's own status says so")

    last_updated = _day_of(entry.get("story_updated"))
    if quiet_after_days > 0 and last_updated is not None:
        quiet_days = (today - last_updated).days
        if quiet_days > quiet_after_days:
            return StoryStatus(ABANDONED, f"no update on its site since {last_updated.isoformat()}")

    return StoryStatus(IN_PROGRESS)


def quiet_after_days_from(prefs) -> int:
    """The "Show unfinished stories as abandoned after" setting in days, or 0 when it is off or unreadable."""
    from ..prefs import KEY_LIBRARY_ABANDONED_AFTER_DAYS

    try:
        raw = prefs.get(KEY_LIBRARY_ABANDONED_AFTER_DAYS) or ""
    except Exception:
        return 0
    try:
        days = int(raw)
    except (TypeError, ValueError):
        return 0
    return max(0, days)
