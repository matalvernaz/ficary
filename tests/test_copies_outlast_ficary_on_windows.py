"""On Windows, text Ficary copies stays on the clipboard after Ficary closes: a story's path or link copied from the story list, and the whole story copied in the reader.

wx on Windows can put a copy on the clipboard as a promise to hand the text over when another program asks for it, and take the promise back as the program ends, leaving nothing to paste, unless the copy was flushed, which hands Windows the text there and then. Someone copying a story's link to paste into an email after closing Ficary would find nothing there. Each copy here is made by a program of its own that copies and ends, as Ficary does, and the clipboard is read afterwards as another program reads it.
"""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the Windows clipboard is the question")

# Each copies ``text`` as Ficary does and sets ``copied`` to whether it says the text got there.
COPIES = {
    "the story list's Copy Path and Copy Link": "from ficary.library.browser import LibraryPanel\ncopied = LibraryPanel._copy_to_clipboard(None, text, 'link')",
    "the reader's copy of the whole story": "from ficary.reader.gui import _put_on_clipboard\ncopied = _put_on_clipboard(text)",
}


@pytest.mark.parametrize("copy", list(COPIES))
def test_a_copy_stays_on_the_clipboard_after_ficary_closes(copy):
    from .test_reader_keys_on_windows import clipboard_text

    # New each time, so what an earlier run left on the clipboard can't pass for it.
    text = f"https://example.org/s/{uuid.uuid4().hex}"
    program = "\n".join([
        "import sys",
        "import wx",
        "app = wx.App(False)",
        "text = sys.argv[1]",
        COPIES[copy],
        "sys.exit(0 if copied else 3)",
    ])
    finished = subprocess.run(
        [sys.executable, "-c", program, text],
        cwd=Path(__file__).resolve().parent.parent,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert finished.returncode == 0, f"the copy said it failed: {finished.stderr}"
    assert clipboard_text() == text, "the text was gone from the clipboard once the program had ended"
