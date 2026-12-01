"""The app exiting for an update ends within seconds, whatever is queued.

ZipExtractor waits for the old process to end before it installs, and
``sys.exit`` first finishes every task already queued on a thread pool.
The launch check for new chapters queues one probe per story, one FFN
story every few seconds, so updates sat waiting for up to two minutes
(2026-12-01). The real exit runs in a child process: ``os._exit`` in
this one would end the test run early and still report success.
"""

import subprocess
import sys
import textwrap
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# Forty half-second tasks queued on one worker: twenty seconds of work
# that a plain sys.exit finishes before the process ends.
CHILD = textwrap.dedent(
    """
    import time
    from concurrent.futures import ThreadPoolExecutor
    from ficary import self_update

    pool = ThreadPoolExecutor(max_workers=1)
    for _ in range(40):
        pool.submit(time.sleep, 0.5)
    self_update.exit_for_helper(grace_s=0.2)
    """
)


def test_the_app_ends_within_the_grace_period_whatever_is_queued():
    started = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-c", CHILD], cwd=REPO, timeout=120,
        capture_output=True, text=True,
    )
    elapsed = time.monotonic() - started
    assert proc.returncode == 0, proc.stderr
    assert elapsed < 10, f"exit took {elapsed:.1f} s; the queued work is 20 s"
