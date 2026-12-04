"""The Mac build holds the ffmpeg and ffprobe in the bundle to the vendored ones apart from their code signatures.

PyInstaller signs every program it bundles again. Up to 2.22.0 the check took the signatures off both copies with codesign and compared what was left, which failed on a Mac running macOS 27 with the programs the same: its codesign writes a smaller signature than the one the vendored programs carry, and taking a signature off leaves the size of the segment that held it as it was. The comparison now in .github/workflows/build-macos.yml sets aside only the three fields that hold the signature's size, and is run here, from the workflow, on made-up programs.
"""

from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build-macos.yml"
STEP = "Run every job Ficary gives ffmpeg, with the bundled pair"
CODE_SIGNATURE_PAGE = 0x4000


def the_comparison(folder: Path) -> Path:
    """The step's comparison program, written out to ``folder``."""
    yaml = pytest.importorskip("yaml")
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["build"]["steps"]
    script = next(step["run"] for step in steps if step.get("name") == STEP)
    starts = script.index("<<'PYTHON'\n") + len("<<'PYTHON'\n")
    ends = script.index("\nPYTHON\n", starts)
    program = folder / "same_program.py"
    program.write_text(script[starts:ends] + "\n", encoding="utf-8")
    return program


def a_program(code: bytes, signature: bytes) -> bytes:
    """A 64-bit Mach-O program as codesign leaves one: a header, a __LINKEDIT segment and a code signature command, then the code and the signature, the segment's size in memory rounded up to a whole page."""
    commands_size = 72 + 16
    code_starts = 32 + commands_size
    signature_starts = code_starts + len(code)
    linkedit_size = len(code) + len(signature)
    in_memory = -(-linkedit_size // CODE_SIGNATURE_PAGE) * CODE_SIGNATURE_PAGE
    header = struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, 2, commands_size, 0, 0)
    segment = struct.pack("<II16sQQQQiiII", 0x19, 72, b"__LINKEDIT", 0x100000000, in_memory, code_starts, linkedit_size, 1, 1, 0, 0)
    signature_command = struct.pack("<IIII", 0x1D, 16, signature_starts, len(signature))
    return header + segment + signature_command + code + signature


def compare(tmp_path: Path, first: bytes, second: bytes) -> subprocess.CompletedProcess:
    (tmp_path / "first").write_bytes(first)
    (tmp_path / "second").write_bytes(second)
    return subprocess.run([sys.executable, str(the_comparison(tmp_path)), str(tmp_path / "first"), str(tmp_path / "second")], capture_output=True, text=True, timeout=60)


CODE = bytes(range(256)) * 60


def test_the_same_program_with_a_smaller_signature_is_the_same(tmp_path):
    """As macOS 27's codesign signs it, beside the vendored copy: the signature, its size and the segment's sizes differ, the program doesn't."""
    vendored = a_program(CODE, b"\x11" * 34736)
    bundled = a_program(CODE, b"\x22" * 16752)
    assert vendored[:32 + 88] != bundled[:32 + 88], "the made-up copies should differ in their sizes, as the real ones did"

    finished = compare(tmp_path, bundled, vendored)

    assert finished.returncode == 0, finished.stderr


@pytest.mark.parametrize("where", [0, len(CODE) // 2, len(CODE) - 1])
def test_one_byte_of_the_program_changed_is_different(tmp_path, where):
    changed = bytearray(CODE)
    changed[where] ^= 0xFF

    finished = compare(tmp_path, a_program(bytes(changed), b"\x22" * 16752), a_program(CODE, b"\x11" * 34736))

    assert finished.returncode == 1


def test_a_file_that_is_not_a_mac_program_is_refused(tmp_path):
    finished = compare(tmp_path, b"MZ" + b"\0" * 200, a_program(CODE, b"\x11" * 64))

    assert finished.returncode != 0
    assert "is not a 64-bit Mach-O program" in finished.stderr
