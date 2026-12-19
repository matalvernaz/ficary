"""Mark, revive, and list abandoned-WIP stories in the library index.

A WIP fic (status != Complete) that hasn't had a new chapter in
years is, practically speaking, dead. ``--update-library`` was
still probing them on every run — one HTTP probe per story per run
to discover nothing has changed, which adds up fast on a library of
thousands of fics where a significant fraction are long-abandoned.

This module lets the user declare a WIP dead by stamping an
``abandoned_at`` ISO timestamp on its library-index entry.
``build_refresh_queue`` skips any entry with that field set, so
subsequent update runs stop spending probes on abandoned work.
Reviving (unmarking) one or all stories is a single CLI flag away
— there's no delete step, just a flag flip, so a silently-restored
author's update path stays painless.

The sweep runs at every round of the check for new chapters, at the
start of every library update and at the end of every scan, with the
Library setting "Mark unfinished stories as abandoned after" (730 days
unless changed; 0 turns it off), and from the command line with
``--scan-library --abandoned-after-days``. Two signals determine
abandonment:

1. **Status is NOT Complete** — finished fics are the
   ``--skip-stale-complete`` feature's territory. Abandonment is
   specifically about WIPs the author has walked away from.
2. **The story last updated on its site more than ``days`` days
   ago**, by the date in its file (the index's ``story_updated``).
   A story whose file gives no date is never marked. The sweep used
   to go by the file's own modified time, and anything that rewrites
   a file resets it (a fresh copy, copying the library to another
   drive), so stories quiet for a decade were never marked (Matt's
   library, 2026-12-17).

A story with new chapters found and not yet downloaded is never
marked: its author is writing again.

Existing ``abandoned_at`` entries are not re-stamped; the mark is
sticky until ``revive_abandoned`` clears it. A story revived by hand
gets ``revived_at`` and the sweep leaves it alone from then on, or the
next sweep would put an old story straight back on the list (Matt chose
this, 2026-12-17). Library > Check Abandoned Stories for Updates asks
the sites about marked stories and revives, without ``revived_at``, the
ones with new chapters.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable

from ..updater import extract_status
from .index import LibraryIndex


SECONDS_PER_DAY = 86400


def _now_iso() -> str:
    """ISO-8601 UTC timestamp matching the shape the library index
    already uses for ``last_scan`` / ``last_probed``. Same format so a
    future reader can compare timestamps across fields with a single
    ``datetime.fromisoformat`` call."""
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class MarkReport:
    """Summary of a :func:`mark_abandoned` sweep.

    Kept as a dataclass (not a bare dict) so callers can rely on
    attribute access and pyright/mypy surface typos in summary-
    rendering code at review time rather than at runtime.
    """

    newly_marked: list[tuple[str, str]] = field(default_factory=list)
    """``(url, relpath)`` pairs marked on this run."""

    already_marked: int = 0
    """Entries that were already abandoned and left alone."""

    kept_complete: int = 0
    """Complete entries skipped — abandonment is a WIP concern."""

    kept_fresh: int = 0
    """WIPs that updated on their site within the threshold, or have new
    chapters waiting — still alive."""

    kept_missing: int = 0
    """Index entries whose file is gone."""

    kept_revived: int = 0
    """Stories revived by hand, which the sweep leaves alone."""

    kept_undated: int = 0
    """WIPs whose file gives no date for their last update on the site,
    so how long they have been quiet isn't known."""

    @property
    def newly_marked_count(self) -> int:
        return len(self.newly_marked)

    def summary(self) -> str:
        if not (self.newly_marked or self.already_marked):
            return "No stories matched the abandonment criteria."
        lines = [
            f"Marked {self.newly_marked_count} stor"
            f"{'y' if self.newly_marked_count == 1 else 'ies'} as abandoned.",
        ]
        if self.already_marked:
            lines.append(
                f"  • {self.already_marked} already-abandoned "
                "entr(y/ies) left alone."
            )
        if self.kept_complete:
            lines.append(
                f"  • {self.kept_complete} Complete stor"
                f"{'y' if self.kept_complete == 1 else 'ies'} ignored "
                "(not a WIP)."
            )
        if self.kept_fresh:
            lines.append(
                f"  • {self.kept_fresh} WIP(s) still within the "
                "threshold — not marked."
            )
        if self.kept_missing:
            lines.append(
                f"  • {self.kept_missing} entr(y/ies) with no file "
                "on disk, skipped."
            )
        if self.kept_revived:
            lines.append(
                f"  • {self.kept_revived} revived by hand, so left alone."
            )
        if self.kept_undated:
            lines.append(
                f"  • {self.kept_undated} with no date for their last "
                "update on the site, so left alone."
            )
        return "\n".join(lines)


def _story_updated_epoch(entry: dict) -> float | None:
    """When the story last updated on its site, as epoch seconds at the
    start of that day (UTC), from the index's ``story_updated``. None
    when the entry has no date or one that can't be read."""
    raw = str(entry.get("story_updated") or "")[:10]
    try:
        day = datetime.strptime(raw, "%Y-%m-%d")
    except ValueError:
        return None
    return day.replace(tzinfo=timezone.utc).timestamp()


def mark_abandoned(
    index: LibraryIndex,
    root: Path,
    days: int,
    *,
    now_epoch: float | None = None,
) -> MarkReport:
    """Stamp ``abandoned_at`` on any WIP stor(y/ies) in ``root``
    that last updated on its site more than ``days`` days ago. A story
    whose file gives no date is left alone.

    The caller is responsible for calling :meth:`LibraryIndex.save`
    afterwards — same contract as :func:`store_hashes` — so a
    script that marks several roots can batch a single save.

    ``now_epoch`` is a test hook; production callers let it default
    to the current wall time.
    """
    import time as _time

    if days <= 0:
        raise ValueError("days must be positive")
    root = Path(root).expanduser().resolve()
    current = _time.time() if now_epoch is None else float(now_epoch)
    cutoff_epoch = current - days * SECONDS_PER_DAY
    stamp = _now_iso()
    report = MarkReport()

    # Late import: refresh imports the index module, as this one does.
    from .refresh import _is_terminal_status
    from .story_status import has_chapters_waiting

    for url, entry in index.stories_in(root):
        if entry.get("abandoned_at"):
            report.already_marked += 1
            continue
        if entry.get("revived_at"):
            report.kept_revived += 1
            continue

        rel = entry.get("relpath") or ""
        path = root / rel
        # A file in a folder that cannot be opened makes exists() raise
        # (Python 3.13 here) where it would answer for a missing one. A
        # rescan puts back the stories of such a folder, and this ended
        # the whole rescan before it was saved.
        try:
            found = path.exists()
        except OSError:
            found = False
        if not found:
            report.kept_missing += 1
            continue

        # The checks that need only the index come first. The sweep runs
        # at every round of the check for new chapters, hourly, and
        # reading every story's file for its status each time would read
        # the whole library.
        if _is_terminal_status(entry.get("status")):
            report.kept_complete += 1
            continue
        if has_chapters_waiting(entry):
            report.kept_fresh += 1
            continue

        # Only the story's own date says how long it has been quiet. A
        # file's date doesn't: a fresh copy or a copy to another drive
        # resets it, and that is the clock that kept stories quiet for
        # years off the list. A story whose file gives no date stays
        # off it, and update checks keep asking about it.
        last_change_epoch = _story_updated_epoch(entry)
        if last_change_epoch is None:
            report.kept_undated += 1
            continue
        if last_change_epoch >= cutoff_epoch:
            report.kept_fresh += 1
            continue

        # Only a story about to be marked has its file read, in case the
        # file says finished where the index doesn't (an index written
        # before the scanner kept the status, or a file edited by hand).
        # Match the terminal-status set used by refresh._is_terminal_status
        # (Complete, Completed, Abandoned).
        try:
            status = extract_status(path) or entry.get("status") or ""
        except Exception:
            status = entry.get("status") or ""
        if _is_terminal_status(status):
            report.kept_complete += 1
            continue

        entry["abandoned_at"] = stamp
        report.newly_marked.append((url, rel))

    return report


def mark_abandoned_urls(
    index: LibraryIndex,
    urls: Iterable[str],
    *,
    roots: Iterable[Path] | None = None,
) -> MarkReport:
    """Manually stamp ``abandoned_at`` on specific stories by URL.

    Unlike :func:`mark_abandoned`, this bypasses the status and date
    checks entirely — it's the "I know this WIP is dead, retire it
    now" action behind the GUI's per-story Mark Abandoned button, so a
    user doesn't have to wait for the day threshold. Already-abandoned entries are counted and left as-is; the
    mark stays sticky until :func:`revive_abandoned` clears it.

    ``roots`` scopes the search (defaults to every indexed library).
    Only ``newly_marked`` and ``already_marked`` are populated — the
    kept_* counters don't apply to a manual mark.
    The caller is responsible for :meth:`LibraryIndex.save`.
    """
    url_set = {u for u in urls if u}
    report = MarkReport()
    if not url_set:
        return report
    stamp = _now_iso()
    root_list = (
        [Path(r) for r in roots]
        if roots is not None
        else [Path(r) for r in index.library_roots()]
    )
    for root in root_list:
        for url, entry in index.stories_in(root):
            if url not in url_set:
                continue
            if entry.get("abandoned_at"):
                report.already_marked += 1
                continue
            entry["abandoned_at"] = stamp
            # Marked by hand: the sweep may treat it as any other story
            # again if it is revived later.
            entry.pop("revived_at", None)
            report.newly_marked.append((url, entry.get("relpath") or ""))
    return report


@dataclass
class ReviveReport:
    """Summary of a :func:`revive_abandoned` call. Split from
    :class:`MarkReport` so callers can tell the two counter shapes
    apart at a glance and tests can pin the exact fields that
    should show up in the CLI summary."""

    revived: list[tuple[str, str]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = []
        if self.revived:
            lines.append(
                f"Revived {len(self.revived)} stor"
                f"{'y' if len(self.revived) == 1 else 'ies'}."
            )
        if self.missing:
            lines.append(
                f"{len(self.missing)} URL(s) had no abandoned entry "
                "in any indexed library."
            )
        if not lines:
            return "Nothing to revive."
        return "\n".join(lines)


def revive_abandoned(
    index: LibraryIndex,
    urls: Iterable[str] | None = None,
    *,
    roots: Iterable[Path] | None = None,
    revive_all: bool = False,
    by_hand: bool = True,
) -> ReviveReport:
    """Clear ``abandoned_at`` on the matching stor(y/ies).

    ``by_hand`` (the default: the story menu, Manage Abandoned Stories,
    ``--revive-abandoned``) also stamps ``revived_at``, so the sweep
    never marks the story again. The check of abandoned stories passes
    False for the ones it found new chapters for: once those are saved,
    the story is quiet again only after another long silence, and then
    it may go back on the list.

    Pass specific ``urls`` to revive a known set — the common case
    when the user learned one story updated again.

    To revive *every* abandoned story in scope (the "I changed my mind,
    unmark everything" path), pass ``urls=None`` AND ``revive_all=True``.
    The explicit kwarg prevents a CLI/GUI plumbing slip-up — formerly a
    caller that forgot to populate ``urls`` would silently bulk-clear
    the entire scope. ``urls=None`` without ``revive_all`` now raises
    ``ValueError``.

    URLs that don't correspond to an abandoned entry in any of the
    searched roots land in :attr:`ReviveReport.missing` so the CLI
    can surface typos or entries the user has already cleaned up.

    The caller is responsible for calling :meth:`LibraryIndex.save`
    afterwards (same contract as :func:`mark_abandoned`).
    """
    report = ReviveReport()
    stamp = _now_iso()
    if roots is None:
        root_list = [Path(r) for r in index.library_roots()]
    else:
        root_list = [Path(r).expanduser().resolve() for r in roots]

    if urls is None:
        if not revive_all:
            raise ValueError(
                "revive_abandoned: urls=None requires revive_all=True. "
                "Pass an explicit URL list or set revive_all=True to "
                "bulk-clear the entire scope."
            )
        for root in root_list:
            for url, entry in index.stories_in(root):
                if entry.pop("abandoned_at", None):
                    if by_hand:
                        entry["revived_at"] = stamp
                    report.revived.append((
                        url, entry.get("relpath") or "",
                    ))
        return report

    url_set = set(urls)
    remaining = set(url_set)
    for root in root_list:
        for url, entry in index.stories_in(root):
            if url in url_set and entry.pop("abandoned_at", None):
                if by_hand:
                    entry["revived_at"] = stamp
                report.revived.append((
                    url, entry.get("relpath") or "",
                ))
                remaining.discard(url)
    report.missing = sorted(remaining)
    return report


@dataclass
class AbandonedListing:
    """One entry in :func:`list_abandoned`'s output, carrying enough
    context for both the CLI text rendering and a future GUI list
    control without the caller reaching into the index internals."""

    root: Path
    url: str
    relpath: str
    title: str
    author: str
    abandoned_at: str
    story_updated: str = ""
    """When the story last updated on its site (YYYY-MM-DD), or empty."""
    last_checked: str = ""
    """When Ficary last asked the site about it (ISO), or empty."""


def list_abandoned(
    index: LibraryIndex,
    *,
    roots: Iterable[Path] | None = None,
) -> list[AbandonedListing]:
    """Return every currently-abandoned story across ``roots``.

    Ordering is ``(root, abandoned_at DESC, relpath)`` — most-
    recently-marked entries surface first so the user reviewing
    their abandonment list scans from "I just declared this dead"
    backwards through time.
    """
    if roots is None:
        root_list = [Path(r) for r in index.library_roots()]
    else:
        root_list = [Path(r).expanduser().resolve() for r in roots]

    rows: list[AbandonedListing] = []
    for root in root_list:
        root_rows: list[AbandonedListing] = []
        for url, entry in index.stories_in(root):
            stamp = entry.get("abandoned_at")
            if not stamp:
                continue
            root_rows.append(AbandonedListing(
                root=Path(root),
                url=url,
                relpath=entry.get("relpath") or "",
                title=entry.get("title") or "",
                author=entry.get("author") or "",
                abandoned_at=str(stamp),
                story_updated=str(entry.get("story_updated") or ""),
                last_checked=str(entry.get("last_probed") or ""),
            ))
        root_rows.sort(
            key=lambda r: (r.abandoned_at, r.relpath),
            reverse=True,
        )
        # Reverse-sort above puts newest first; .reverse() on the
        # relpath tiebreaker would be wrong, so the sort key does
        # both together with the outer reverse=True. Explicit
        # secondary sort on relpath alone handles ties cleanly.
        rows.extend(root_rows)
    return rows


def mark_quiet_stories(
    roots: Iterable[Path],
    days: int,
    *,
    index_path: Path | None = None,
    now_epoch: float | None = None,
) -> list[tuple[Path, str, str]]:
    """Run the sweep over every library folder in ``roots`` and save the
    index if it marked anything. Returns ``(root, url, title)`` for each
    story it marked; nothing when ``days`` is 0 or less (the setting is
    off). For the check for new chapters, the library update and the
    scan, each of which runs it before asking any site."""
    if days <= 0:
        return []
    from .index import IndexConflictError

    roots = [Path(root).expanduser().resolve() for root in roots]
    # Another writer (a library update stamping what it checked, a
    # downloaded story being indexed) may save the index between this
    # load and this save; the save then refuses rather than overwrite
    # theirs. Once more on their copy, as record_downloaded_file does.
    for attempt in range(2):
        index = LibraryIndex.load(index_path)
        marked: list[tuple[Path, str, str]] = []
        for root in roots:
            report = mark_abandoned(index, root, days, now_epoch=now_epoch)
            titles = {url: str(entry.get("title") or "") for url, entry in index.stories_in(root)}
            for url, relpath in report.newly_marked:
                marked.append((root, url, titles.get(url) or Path(relpath).stem))
        if not marked:
            return []
        try:
            index.save()
            return marked
        except IndexConflictError:
            if attempt == 1:
                raise
    return []


CHECK_ABANDONED_WITHIN_YEARS = (3, 5, 10)
"""The choices Check Abandoned Stories for Updates offers, besides every
abandoned story: those that last updated on their site within this many
years. A story quiet for three years comes back more often than one
quiet for fifteen, and on FanFiction.net each costs six seconds."""

DAYS_PER_YEAR = 365


def abandoned_to_check(
    index: LibraryIndex,
    root: Path,
    *,
    within_years: int | None,
    today: date | None = None,
) -> set[str]:
    """The addresses of the stories marked abandoned in ``root`` that last
    updated on their site within ``within_years`` years, or every marked
    story when it is None. A story whose file gives no date counts only
    for every story, since how long it has been quiet isn't known."""
    today = today or date.today()
    root = Path(root).expanduser().resolve()
    chosen: set[str] = set()
    for url, entry in index.stories_in(root):
        if not entry.get("abandoned_at"):
            continue
        if within_years is None:
            chosen.add(url)
            continue
        updated_epoch = _story_updated_epoch(entry)
        if updated_epoch is None:
            continue
        last_updated = datetime.fromtimestamp(updated_epoch, tz=timezone.utc).date()
        if last_updated >= _years_before(today, within_years):
            chosen.add(url)
    return chosen


def _years_before(day: date, years: int) -> date:
    """The same day of the year ``years`` years before ``day``: calendar
    years, so five years back from 2026-12-17 is 2021-12-17 whatever leap
    days fell between. 29 February goes back to 28 February."""
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def _days_in_words(days: int) -> str:
    """``days`` as a person says it: "2 years" for 730, else "45 days"."""
    if days >= DAYS_PER_YEAR and days % DAYS_PER_YEAR == 0:
        years = days // DAYS_PER_YEAR
        return "1 year" if years == 1 else f"{years} years"
    return "1 day" if days == 1 else f"{days} days"


def marked_quiet_line(marked: list[tuple[Path, str, str]], days: int) -> str:
    """The status pane's line for what :func:`mark_quiet_stories` marked."""
    quiet_for = _days_in_words(days)
    if len(marked) == 1:
        title = marked[0][2]
        return (
            f"Marked “{title}” abandoned: no update on its site in over {quiet_for}. "
            "Update checks skip it now; Library > Check Abandoned Stories for Updates checks it."
        )
    return (
        f"Marked {len(marked)} stories abandoned: no update on their site in over {quiet_for}. "
        "Update checks skip them now; Library > Check Abandoned Stories for Updates checks them."
    )

