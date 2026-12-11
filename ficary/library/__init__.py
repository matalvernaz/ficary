"""Library manager: scan a directory of story files, identify them,
track them in a persistent index, and sort downloads by category.

Works with ficary's own output as well as files produced by other
downloaders (FanFicFare, FicHub, bare HTML scrapes) when enough
metadata survived.
"""

from .abandoned import (
    AbandonedListing,
    MarkReport,
    ReviveReport,
    list_abandoned,
    mark_abandoned,
    mark_abandoned_urls,
    revive_abandoned,
)
from .candidate import Confidence, StoryCandidate
from .doctor import HealReport, IntegrityReport, check_integrity, heal
from .edits import (
    BootstrapReport,
    CountChange,
    ScanReport,
    SilentEdit,
    bootstrap_hashes,
    scan_edits,
)
from .find import LibraryMatch, search_index
from .mirrors import MirrorCandidate, chapter_text, find_mirrors
from .hashes import (
    ChapterHashUnavailable,
    compute_local_hashes,
    store_hashes,
    stored_hashes,
)
from .stats import LibraryStats, compute_stats

__all__ = [
    "Confidence",
    "StoryCandidate",
    "IntegrityReport",
    "HealReport",
    "check_integrity",
    "heal",
    "LibraryStats",
    "compute_stats",
    "LibraryMatch",
    "search_index",
    "chapter_text",
    "MirrorCandidate",
    "find_mirrors",
    "AbandonedListing",
    "MarkReport",
    "ReviveReport",
    "mark_abandoned",
    "mark_abandoned_urls",
    "revive_abandoned",
    "list_abandoned",
    # ``backup`` is intentionally NOT re-exported. Callers should
    # ``from ficary.library import backup`` (submodule import) — the
    # earlier ``from . import backup`` re-export inside ``__all__``
    # leaked the whole module as a public API surface and blurred the
    # boundary between top-level helpers and internal mutators.
    "ChapterHashUnavailable",
    "compute_local_hashes",
    "store_hashes",
    "stored_hashes",
    "BootstrapReport",
    "ScanReport",
    "SilentEdit",
    "CountChange",
    "bootstrap_hashes",
    "scan_edits",
]
