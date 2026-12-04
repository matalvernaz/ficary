"""Writes the list of the files a Windows build puts in _internal.

build-windows.yml runs this on dist/ficary as the last step before the
zip is made. After an in-app update the next start reads it, beside the
list of the version it replaced, to tell the files an earlier version
left in _internal from anything else there; see
self_update.write_program_file_list and _sweep_leftovers.

Usage: python tools/list_program_files.py dist/ficary
"""
import sys
from pathlib import Path

from ficary import __version__
from ficary.self_update import write_program_file_list

# The files in _internal of every Windows release before the lists
# began, read from each release's zip. Each download carries a copy.
EARLIER_RELEASES = Path(__file__).resolve().with_name("program-files-before-lists.txt")


def main() -> int:
    program_folder = Path(sys.argv[1])
    written = write_program_file_list(program_folder, __version__, EARLIER_RELEASES)
    count = len(written.read_text(encoding="utf-8").splitlines())
    print(f"Listed {count} files of Ficary {__version__} in {written}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
