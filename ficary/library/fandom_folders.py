"""Which folder of a library a fandom's stories are already kept in.

A new download is sorted into a folder named after its fandom, as the site names it. A library that was sorted by hand names its folders its own way: the stories FanFiction.net files under "A Song of Ice and Fire" may be in a folder called "Game of Thrones". Going by the site's name alone, the next download of that fandom found no folder of that name, asked to make one, and a second folder for the fandom appeared beside the one that held all the others (2026-12-05: "it created a folder for a fandom I already have a folder for").

The library's index holds the fandom of every story in it and the folder each one is in. So the folder a fandom is kept in can be read from where its stories are, whatever the folder is called.

The rule was set against a real index of 819 stories. There, one folder held 413 stories under the folder's own name and 5 under the name another site gives the same fandom, which is why a fandom need not be a large part of its folder when the two names agree, and why one stray story of some other fandom must never be enough.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Callable, Iterable

from .template import parse_category

# Stories of a fandom are a fair part of a folder when they are at least one in this many of its stories. Under that, the folder is somebody's favourites or a shelf of several fandoms that happens to hold a few. It is not "most of the folder", because fandoms that belong together are kept together, and they share the folder between them.
ONE_STORY_IN_THIS_MANY = 4

# One story can have been put in a folder by mistake, or by a download whose Save to folder was left on that folder. Two of the same fandom are taken as meant.
STORIES_THAT_SHOW_IT_WAS_MEANT = 2

# Folders people keep that are no fandom's, besides the ones the scan already knows (``identifier._NON_FANDOM_FOLDER_NAMES``). A folder of favourites holds a few stories of many fandoms, and a new download is not a favourite yet.
OTHER_FOLDERS_THAT_ARE_NO_FANDOMS = frozenset({
    "favorites", "favourites", "to read", "completed", "finished", "crossovers", "crossover",
})


def folders_that_are_no_fandoms(*bucket_folders) -> set[str]:
    """The names of the folders that are never a fandom's own: the ones this library uses for crossovers, adult stories and original stories (``bucket_folders``, any of which may be None), and the names people give a folder of whatever is left over."""
    from .identifier import _NON_FANDOM_FOLDER_NAMES

    names = set(_NON_FANDOM_FOLDER_NAMES) | set(OTHER_FOLDERS_THAT_ARE_NO_FANDOMS)
    for folder in bucket_folders:
        if folder:
            names.add(str(folder).casefold())
    return names


def fandoms_of(entry: dict) -> list[str]:
    """The fandoms of one indexed story, under the names a new download is sorted by.

    The index keeps what the story's file says, which for FanFiction.net is the site's whole trail ("Books > A Song of Ice and Fire") and for a crossover is one string naming both. ``parse_category`` is what turns a new download's category into fandoms, so the same is done here."""
    names = []
    for kept in entry.get("fandoms") or []:
        if isinstance(kept, str):
            names.extend(parse_category(kept))
    return names


def top_folder_of(relpath) -> str | None:
    """The folder of the library a story's file is in: the first part of its path. None for a file in the library's own folder. The index keeps paths as the system that scanned them writes them, so either slash divides."""
    if not isinstance(relpath, str):
        return None
    parts = [part for part in re.split(r"[\\/]", relpath) if part]
    if len(parts) < 2:
        return None
    return parts[0]


def is_a_folder_of(library: Path, name: str) -> bool:
    """Whether ``name`` is a folder directly inside ``library``. A name that leads somewhere else ("..", or a drive on Windows) is not: the names come from the index's paths, and a download must not leave the library because an index was edited by hand or damaged."""
    if name in (".", "..") or Path(name).name != name:
        return False
    return (library / name).is_dir()


def _words_of(name: str) -> list[str]:
    """The words of a name, without capitals or punctuation. A folder's name has an underscore where the fandom's had a character no folder may have, so an underscore divides words too."""
    return re.findall(r"[^\W_]+", name.casefold())


def one_name_is_within_the_other(folder: str, fandom: str) -> bool:
    """Whether one of the two names is the other with words added: "Game of Thrones" and "Game of Thrones (TV)", or "A Song of Ice and Fire" and "A Song of Ice and Fire - George R. R. Martin". Whole words, together and in order, so "Star Wars" is not within "Star Trek" and "It" is not within "Italy"."""
    shorter, longer = sorted((_words_of(folder), _words_of(fandom)), key=len)
    if not shorter:
        return False
    for start in range(len(longer) - len(shorter) + 1):
        if longer[start:start + len(shorter)] == shorter:
            return True
    return False


def folder_a_fandom_is_kept_in(
    fandom: str,
    entries: Iterable[dict],
    *,
    not_fandom_folders: Iterable[str],
    is_a_folder: Callable[[str], bool],
) -> str | None:
    """The folder that holds the library's stories of ``fandom``, or None when no folder can be said to.

    ``entries`` are the index's stories. ``not_fandom_folders`` are the names of folders that hold whatever has no folder of its own (Misc, Adult, Original Works and the like), which are never a fandom's folder. ``is_a_folder`` says whether a folder of that name is still in the library: the index can be older than the folders.

    Only a story of this one fandom counts: a crossover is kept with the crossovers. A folder is where the fandom is kept when either holds:

    - Its name and the fandom's agree (``one_name_is_within_the_other``) and it holds a story of the fandom. One is enough: the names say it is no stray.
    - It holds two or more stories of the fandom, and they are a fair part of what it holds (``ONE_STORY_IN_THIS_MANY``).

    Of several such folders, the one with the most stories of the fandom.

    None is the careful answer: the story is then sorted by the site's name, and the main window asks before it makes that folder.
    """
    wanted = fandom.casefold()
    left_out = {name.casefold() for name in not_fandom_folders}

    # How many stories of each single fandom every folder holds.
    held_by_folder: dict[str, Counter] = {}
    for entry in entries:
        # An index edited by hand can hold anything. One entry that is no entry does not spoil the rest.
        if not isinstance(entry, dict):
            continue
        folder = top_folder_of(entry.get("relpath"))
        if folder is None or folder.casefold() in left_out:
            continue
        fandoms = fandoms_of(entry)
        if len(fandoms) != 1:
            continue
        held_by_folder.setdefault(folder, Counter())[fandoms[0].casefold()] += 1

    # The folders that can be said to be where this fandom is kept, with how many of its stories each holds.
    candidates = []
    for folder, held in held_by_folder.items():
        of_this_fandom = held.get(wanted, 0)
        if of_this_fandom == 0:
            continue
        a_fair_part = of_this_fandom * ONE_STORY_IN_THIS_MANY >= sum(held.values())
        meant = of_this_fandom >= STORIES_THAT_SHOW_IT_WAS_MEANT
        if not (meant and a_fair_part) and not one_name_is_within_the_other(folder, fandom):
            continue
        if not is_a_folder(folder):
            continue
        candidates.append((-of_this_fandom, folder.casefold(), folder))
    if not candidates:
        return None
    # The most stories first; between two that hold as many, the first by name, so the answer is the same every time.
    candidates.sort()
    return candidates[0][2]
