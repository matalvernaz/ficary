"""Starting Ficary while it is open brings the open window to the front instead of opening a second copy, which wrote over the first one's settings and library index and fought it for the log file (Matt, 2026-12-05).

Most of these run the real hold, pipe or socket and all, inside the test, with the window's side stood in for. Where it matters that the copies are separate programs, they are: a copy that ends without letting go, launches at the same moment, launches whose environments look in different places, and on Windows the real window brought to the front past Windows' rules about who may take it.
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path

import pytest

from ficary import single_instance
from ficary.single_instance import BUSY, CLOSING, KEPT_BACK, SHOWN

REPO_ROOT = Path(__file__).resolve().parents[1]
STAND_IN = Path(__file__).with_name("second_launch_window.py")
ON_WINDOWS = sys.platform == "win32"


def make_private_folder(prefix):
    """Linux and macOS: a folder only this user can open, short enough for a socket's path."""
    folder = Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    os.chmod(folder, 0o700)
    return folder


@pytest.fixture(autouse=True)
def own_private_folder(monkeypatch):
    """Linux and macOS: a private folder of the test's own for the sockets, so no test touches the real one."""
    if ON_WINDOWS:
        yield None
        return
    folder = make_private_folder("fsi-")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(folder))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def settings_folder(tmp_path):
    folder = tmp_path / "settings"
    folder.mkdir()
    return folder


@pytest.fixture
def guards():
    """Every hold a test takes through :func:`take`, let go of at its end."""
    taken = []
    yield taken
    for guard in taken:
        guard.release()


@pytest.fixture
def quick(monkeypatch):
    """Waits of a second or two, for the tests where a launch has to give up."""
    monkeypatch.setattr(single_instance, "REQUEST_WAIT_S", 0.5)
    monkeypatch.setattr(single_instance, "SHOW_WAIT_S", 0.5)
    monkeypatch.setattr(single_instance, "GIVE_UP_AFTER_S", 1.5)


def take(guards, folder, told=None):
    """Launch as Ficary does: the hold, or None when the launch handed over. What the user would be told goes in ``told``; without it, being told anything fails the test.

    Noted and checked afterwards rather than raised: the launch keeps going whatever telling the user does, a failed test included.
    """
    said = [] if told is None else told
    guard = single_instance.claim(folder, tell_user=said.append)
    if told is None:
        assert said == [], f"the user was told why no window opened (answer {said[0]!r})"
    if guard is not None:
        guards.append(guard)
    return guard


def claim_within(folder, seconds, told):
    """Launch on a thread of its own and fail if it hasn't finished in ``seconds``: for the launches whose trouble would be waiting for ever."""
    outcome = {}
    launch = threading.Thread(target=lambda: outcome.update(guard=single_instance.claim(folder, tell_user=told.append)), daemon=True)
    launch.start()
    launch.join(seconds)
    assert not launch.is_alive(), f"the launch was still waiting after {seconds} seconds"
    return outcome["guard"]


def run_now(call):
    """Stands in for wx.CallAfter: runs the window's side at once, on the thread answering the launch."""
    call()


def window_that_comes_up(brought):
    """Stands in for the window: notes each time it is brought up."""

    def bring_up():
        brought.append("brought up")
        return SHOWN

    return bring_up


def connect(folder):
    """A raw conversation with the copy holding ``folder``, for the tests of launches that misbehave."""
    channel, _holder = single_instance._connect(single_instance._Place.for_folder(folder), time.monotonic() + 5)
    return channel


def hello_from(channel):
    assert channel.receive(time.monotonic() + 5) == {"ficary": single_instance.PROTOCOL}


def test_the_first_launch_holds_its_settings_folder(settings_folder, guards):
    guard = take(guards, settings_folder)

    assert guard is not None and guard.holds_the_folder
    guard.release()
    assert not guard.holds_the_folder


def test_a_second_launch_brings_up_the_open_window_and_opens_none(settings_folder, guards):
    first = take(guards, settings_folder)
    brought = []
    first.start_answering(window_that_comes_up(brought), run_now)

    second = take(guards, settings_folder)

    assert second is None
    assert brought == ["brought up"]
    assert first.holds_the_folder


def test_every_later_launch_brings_it_up_again(settings_folder, guards):
    first = take(guards, settings_folder)
    brought = []
    first.start_answering(window_that_comes_up(brought), run_now)

    launches = [take(guards, settings_folder) for _ in range(3)]

    assert launches == [None, None, None]
    assert brought == ["brought up"] * 3


def test_a_launch_while_the_window_is_still_opening_leaves_it_to_open(settings_folder, guards):
    """The hold is taken before the window is made, which takes seconds; a launch then ends quietly and at once, since the window is about to show by itself."""
    take(guards, settings_folder)
    started = time.monotonic()

    assert take(guards, settings_folder) is None
    assert time.monotonic() - started < 3


def test_a_launch_while_the_window_is_closing_waits_and_then_opens_its_own(settings_folder, guards):
    first = take(guards, settings_folder)
    first.start_answering(lambda: CLOSING, run_now)
    threading.Timer(0.6, first.release).start()
    started = time.monotonic()

    second = take(guards, settings_folder)

    assert second is not None and second.holds_the_folder
    assert 0.5 < time.monotonic() - started < 5


def test_a_launch_waiting_on_a_window_that_closes_meanwhile_opens_its_own(settings_folder, guards):
    """The window never gets to the launch's ask (it is closing), and letting go of the hold answers the launch at once instead of after the whole wait."""
    first = take(guards, settings_folder)
    first.start_answering(window_that_comes_up([]), lambda call: None)
    threading.Timer(0.6, first.release).start()
    started = time.monotonic()

    second = take(guards, settings_folder)

    assert second is not None and second.holds_the_folder
    assert time.monotonic() - started < single_instance.SHOW_WAIT_S / 2


def test_a_window_that_never_comes_up_is_said_once(settings_folder, guards, quick):
    first = take(guards, settings_folder)
    asked = []
    first.start_answering(window_that_comes_up([]), asked.append)
    told = []

    assert take(guards, settings_folder, told) is None
    assert told == [BUSY]
    # Asked once: a window that is stuck isn't asked again and again.
    assert len(asked) == 1


def test_a_launch_gives_up_at_its_one_deadline_whatever_it_is_waiting_for(settings_folder, guards, monkeypatch):
    """The window takes its time (up to 20 seconds) but the launch has 1.5 all told, and goes when they're up, not when the window's time is."""
    monkeypatch.setattr(single_instance, "GIVE_UP_AFTER_S", 1.5)
    first = take(guards, settings_folder)
    first.start_answering(window_that_comes_up([]), lambda call: None)
    told = []
    started = time.monotonic()

    assert claim_within(settings_folder, 10, told) is None
    assert told == [BUSY]
    assert 1.4 < time.monotonic() - started < 4


@pytest.mark.parametrize(
    ("holder", "launch_can_bring_it_up", "launch_tried", "told"),
    [
        (4242, True, [4242], []),
        (4242, False, [4242], [BUSY]),
        (None, True, [], [BUSY]),
    ],
    ids=["the launch puts it in front", "the launch can't either", "no program number to go by"],
)
def test_a_window_windows_kept_back_is_put_in_front_by_the_launch(settings_folder, guards, monkeypatch, holder, launch_can_bring_it_up, launch_tried, told):
    """Windows keeps the open copy from the front unless the program the user just started lets it; if it still does, the launch, being that program, tries itself. When that fails too, the user is told once."""
    real_connect = single_instance._connect
    monkeypatch.setattr(single_instance, "_connect", lambda place, give_up_at: (real_connect(place, give_up_at)[0], holder))
    monkeypatch.setattr(single_instance, "_runs_as_this_account", lambda number: True)
    monkeypatch.setattr(single_instance, "let_it_take_the_front", lambda number: None)
    tried = []

    def bring_it_up_from_the_launch(number, give_up_at=None):
        tried.append(number)
        return launch_can_bring_it_up

    monkeypatch.setattr(single_instance, "bring_its_window_to_the_front", bring_it_up_from_the_launch)
    first = take(guards, settings_folder)
    first.start_answering(lambda: KEPT_BACK, run_now)
    said = []

    assert take(guards, settings_folder, said) is None
    assert tried == launch_tried
    assert said == told


class FrontOfTheScreen:
    """Stands in for Windows' window calls as far as the front goes: what is in front reaches the window put there only after ``arrives_after`` looks, as when that window is another program's."""

    def __init__(self, in_front, arrives_after=0):
        self.in_front = in_front
        self.arrives_after = arrives_after
        self.put_in_front = []
        self.looks = 0

    def SetForegroundWindow(self, window):
        self.put_in_front.append(window)
        return 1

    def GetForegroundWindow(self):
        self.looks += 1
        if self.put_in_front and self.looks > self.arrives_after:
            return self.put_in_front[-1]
        return self.in_front


def test_the_launch_waits_for_the_window_it_put_in_front_to_get_there(monkeypatch):
    """Windows brings another program's window to the front when that program next reads its messages, a moment later, so the launch waits for it instead of judging straight away."""
    screen = FrontOfTheScreen(in_front=11, arrives_after=3)
    monkeypatch.setattr(single_instance, "_user32", lambda: screen)
    monkeypatch.setattr(single_instance, "_window_last_in_front", lambda user32, number: 77)

    assert single_instance.bring_its_window_to_the_front(4242)
    assert screen.put_in_front == [77]


def test_the_launch_stops_waiting_for_a_window_windows_never_brings(monkeypatch):
    screen = FrontOfTheScreen(in_front=11, arrives_after=10**9)
    monkeypatch.setattr(single_instance, "_user32", lambda: screen)
    monkeypatch.setattr(single_instance, "_window_last_in_front", lambda user32, number: 77)
    outcome = []
    # On a thread of its own, so a launch that waited for ever fails the test instead of stopping the run.
    waiting = threading.Thread(target=lambda: outcome.append(single_instance.bring_its_window_to_the_front(4242, time.monotonic() + 0.3)), daemon=True)
    waiting.start()
    waiting.join(5)

    assert not waiting.is_alive(), "the launch was still waiting for the window after 5 seconds"
    assert outcome == [False]


def test_restoring_the_main_window_brings_up_what_was_hidden_with_it(monkeypatch):
    """Windows+D with a dialog open minimizes the main window and hides the dialog with it. Restoring the main window shows the dialog again, and the dialog, where the keys go, is what comes up, not the main window it switches off."""

    class MinimizedFrame:
        restored = False

        def IsIconized(self):
            return not self.restored

        def Iconize(self, minimize):
            self.restored = not minimize

        def IsShown(self):
            return True

        def Show(self):
            pass

        def GetHandle(self):
            return 10

    frame = MinimizedFrame()
    screen = FrontOfTheScreen(in_front=11)
    monkeypatch.setattr(single_instance, "_user32", lambda: screen)
    # The dialog, 20, can be seen only once the main window is back.
    monkeypatch.setattr(single_instance, "_window_last_in_front", lambda user32, number: 20 if frame.restored else None)

    assert single_instance._front_on_windows(frame)
    assert frame.restored
    assert screen.put_in_front == [20]


def test_a_window_whose_bringing_up_fails_is_said_and_not_opened_again(settings_folder, guards):
    first = take(guards, settings_folder)

    def broken():
        raise RuntimeError("the window's own trouble")

    first.start_answering(broken, run_now)
    told = []

    assert take(guards, settings_folder, told) is None
    assert told == [BUSY]


def test_a_launch_that_cannot_reach_the_copy_holding_the_folder_gives_up_and_says_so(settings_folder, quick):
    place = single_instance._Place.for_folder(settings_folder)
    if ON_WINDOWS:
        handle = single_instance._new_pipe(place.pipe_name, first=True)

        def let_go():
            single_instance._close_handle(handle)
    else:
        import fcntl

        descriptor = os.open(place.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def let_go():
            os.close(descriptor)
    told = []
    started = time.monotonic()
    try:
        outcome = claim_within(settings_folder, 10, told)
    finally:
        let_go()

    assert outcome is None
    assert told == [None]
    assert single_instance.GIVE_UP_AFTER_S <= time.monotonic() - started < single_instance.GIVE_UP_AFTER_S + 2


class CopyThatSays:
    """Linux and macOS: a stand-in for the copy holding a folder that says ``hello`` to each launch, exactly as given, and nothing more."""

    def __init__(self, folder, hello):
        self.place = single_instance._Place.for_folder(folder)
        self.hello = hello
        self.stop = threading.Event()
        self.connections = []

    def __enter__(self):
        import fcntl
        import socket

        self.descriptor = os.open(self.place.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(self.descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        socket_path = single_instance.socket_path_for(self.place.key)
        self.listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listening.bind(os.fspath(socket_path))
        self.listening.listen(8)
        self.listening.settimeout(0.1)
        os.write(self.descriptor, single_instance._encode({"socket": os.fspath(socket_path)}))
        self.thread = threading.Thread(target=self._say_hello, daemon=True)
        self.thread.start()
        return self

    def _say_hello(self):
        import socket

        while not self.stop.is_set():
            try:
                connection, _address = self.listening.accept()
            except socket.timeout:
                continue
            self.connections.append(connection)
            connection.sendall(self.hello)

    def __exit__(self, *problem):
        self.stop.set()
        self.thread.join(5)
        for connection in self.connections:
            connection.close()
        self.listening.close()
        os.close(self.descriptor)


@pytest.mark.skipif(ON_WINDOWS, reason="a Windows pipe delivers each message whole")
def test_a_copy_that_stops_halfway_through_saying_hello_holds_up_no_launch(settings_folder, quick):
    told = []
    started = time.monotonic()
    with CopyThatSays(settings_folder, b'{"ficary"'):
        assert claim_within(settings_folder, 10, told) is None

    assert told == [None]
    assert time.monotonic() - started < single_instance.GIVE_UP_AFTER_S + 2


@pytest.mark.skipif(ON_WINDOWS, reason="a Windows pipe delivers each message whole")
def test_a_launch_that_stops_halfway_through_its_ask_holds_up_nothing(settings_folder, guards, monkeypatch):
    monkeypatch.setattr(single_instance, "REQUEST_WAIT_S", 0.5)
    first = take(guards, settings_folder)
    brought = []
    first.start_answering(window_that_comes_up(brought), run_now)
    with connect(settings_folder) as halfway:
        hello_from(halfway)
        halfway._socket.sendall(b'{"ask": "sh')

        # The copy holding the folder stops waiting for the rest and hangs up.
        with pytest.raises((EOFError, OSError)):
            halfway.receive(time.monotonic() + 3)
        assert take(guards, settings_folder) is None
    assert brought == ["brought up"]


@pytest.mark.skipif(ON_WINDOWS, reason="a Windows pipe refuses a message longer than asked for by itself")
def test_a_message_longer_than_any_of_ficarys_is_refused_without_reading_on(settings_folder, guards):
    take(guards, settings_folder)
    with connect(settings_folder) as stranger:
        hello_from(stranger)
        started = time.monotonic()
        try:
            stranger._socket.sendall(b"x" * (single_instance.MAX_MESSAGE_BYTES * 4))
        except OSError:
            pass

        with pytest.raises((EOFError, OSError)):
            stranger.receive(time.monotonic() + 3)
        assert time.monotonic() - started < single_instance.REQUEST_WAIT_S / 2


def test_a_message_nested_too_deep_to_read_is_not_a_message():
    """Reading JSON nested thousands deep runs out of room (RecursionError), which must count as not a message, not stop Ficary opening."""
    with pytest.raises(ValueError):
        single_instance._decode(b"[" * 100_000 + b"]" * 100_000)


def test_releasing_lets_the_next_launch_open_at_once(settings_folder, guards):
    first = take(guards, settings_folder)
    first.release()
    started = time.monotonic()

    second = take(guards, settings_folder)

    assert second is not None and second.holds_the_folder
    assert time.monotonic() - started < 1.5


def test_letting_go_does_not_wait_for_a_launch_that_never_asks(settings_folder, guards):
    """A launch that connects and never asks is dropped the moment the window lets go, not after the wait for its ask: on Windows its copy of the pipe would keep the hold, and with it the folder, from the next window."""
    first = take(guards, settings_folder)
    first.start_answering(window_that_comes_up([]), run_now)
    with connect(settings_folder) as silent:
        hello_from(silent)
        started = time.monotonic()
        first.release()
        letting_go_took = time.monotonic() - started

        with pytest.raises((EOFError, OSError)):
            silent.receive(time.monotonic() + 2)
    assert letting_go_took < 1.5
    assert take(guards, settings_folder) is not None


def test_another_settings_folder_opens_side_by_side(tmp_path, guards):
    one = tmp_path / "one install"
    other = tmp_path / "other install"
    one.mkdir()
    other.mkdir()

    assert take(guards, one) is not None
    assert take(guards, other) is not None


def test_the_same_folder_written_another_way_is_the_same_hold(settings_folder):
    roundabout = settings_folder / "sub" / ".."
    (settings_folder / "sub").mkdir()

    assert single_instance.key_for(roundabout) == single_instance.key_for(settings_folder)


@pytest.mark.skipif(not ON_WINDOWS, reason="Windows takes a folder's name in any capitals")
def test_on_windows_the_same_folder_in_other_capitals_is_the_same_hold(settings_folder):
    shouting = Path(str(settings_folder).upper())

    assert single_instance.key_for(shouting) == single_instance.key_for(settings_folder)


@pytest.mark.skipif(not ON_WINDOWS, reason="Windows' pipe names are shared by every account on the computer")
def test_on_windows_the_hold_is_this_accounts_by_its_security_id():
    assert single_instance._user_name() == single_instance._this_users_sid()
    assert single_instance._user_name().startswith("S-1-")


def test_a_check_that_fails_opens_ficary_anyway(settings_folder, monkeypatch, caplog):
    def broken(place):
        raise OSError("the check's own trouble")

    monkeypatch.setattr(single_instance, "_take", broken)
    told = []

    guard = single_instance.claim(settings_folder, tell_user=told.append)

    assert guard is not None and not guard.holds_the_folder
    assert told == []
    assert "opens anyway" in caplog.text
    guard.start_answering(window_that_comes_up([]), run_now)
    guard.release()


def test_unexpected_trouble_asking_the_open_copy_opens_ficary_anyway(settings_folder, guards, monkeypatch, caplog):
    take(guards, settings_folder)

    def broken(place, give_up_at):
        raise TypeError("trouble nobody expected")

    monkeypatch.setattr(single_instance, "_ask_to_come_up", broken)
    told = []

    guard = single_instance.claim(settings_folder, tell_user=told.append)

    assert guard is not None and not guard.holds_the_folder
    assert told == []
    assert "opens anyway" in caplog.text


def test_trouble_saying_why_no_window_opened_still_ends_the_launch(settings_folder, guards, caplog):
    first = take(guards, settings_folder)
    first.start_answering(lambda: BUSY, run_now)

    def broken(answer):
        raise RuntimeError("no message box today")

    assert single_instance.claim(settings_folder, tell_user=broken) is None
    assert "couldn't say why" in caplog.text


def test_the_launch_lets_the_open_copy_take_the_front_before_asking(settings_folder, guards, monkeypatch):
    """Windows only lets the program the user just started put a window in front, so the launch passes that on to the open copy before asking it to come up, as Chromium does: to the program Windows says is at the other end of the pipe, never one the other end names."""
    happened = []
    real_connect = single_instance._connect
    monkeypatch.setattr(single_instance, "_connect", lambda place, give_up_at: (real_connect(place, give_up_at)[0], 4242))
    monkeypatch.setattr(single_instance, "_runs_as_this_account", lambda number: True)

    def allow(number):
        # Slow, so a window asked before the leave was passed on would come up first.
        time.sleep(0.3)
        happened.append(("allowed", number))

    monkeypatch.setattr(single_instance, "let_it_take_the_front", allow)
    first = take(guards, settings_folder)
    first.start_answering(lambda: happened.append(("brought up",)) or SHOWN, run_now)

    assert take(guards, settings_folder) is None
    assert happened == [("allowed", 4242), ("brought up",)]


def test_the_open_copy_is_the_program_windows_says_is_at_the_other_end(settings_folder, guards):
    take(guards, settings_folder)
    channel, holder = single_instance._connect(single_instance._Place.for_folder(settings_folder), time.monotonic() + 5)
    with channel:
        assert holder == (os.getpid() if ON_WINDOWS else None)


def test_leave_to_take_the_front_goes_to_one_program_never_to_any(monkeypatch):
    """AllowSetForegroundWindow's -1 means every program; nothing the other end says can make the launch pass that on."""
    import ctypes

    granted = []

    class Grant:
        def __call__(self, number):
            granted.append(number)
            return 1

    class User32:
        AllowSetForegroundWindow = Grant()

    with monkeypatch.context() as patch:
        patch.setattr(ctypes, "WinDLL", lambda name, **options: User32(), raising=False)
        patch.setattr(single_instance.sys, "platform", "win32")
        for number in (0, -1, 0xFFFFFFFF, 1234):
            single_instance.let_it_take_the_front(number)

    assert granted == [1234]


@pytest.mark.parametrize(
    "message",
    [b"\xff\xfe not a message at all", b"[1, 2, 3]", b"[" * 2000 + b"]" * 2000, b'{"ask": "show"', b'{"ask": "quit"}', b"x" * 6000],
    ids=["not text", "not an object", "nested deep", "cut short", "an ask that isn't Ficary's", "longer than any of Ficary's"],
)
def test_a_message_that_is_not_one_is_dropped_and_the_next_launch_still_answered(settings_folder, guards, message):
    first = take(guards, settings_folder)
    brought = []
    first.start_answering(window_that_comes_up(brought), run_now)
    with connect(settings_folder) as stranger:
        hello_from(stranger)
        stranger.send_bytes(message)

        assert take(guards, settings_folder) is None
    assert brought == ["brought up"]


def test_a_launch_that_never_asks_holds_up_none_after_it(settings_folder, guards):
    first = take(guards, settings_folder)
    brought = []
    first.start_answering(window_that_comes_up(brought), run_now)
    with connect(settings_folder) as silent:
        hello_from(silent)
        started = time.monotonic()

        assert take(guards, settings_folder) is None
        assert time.monotonic() - started < 3
    assert brought == ["brought up"]


PICKLE_RAN = []


def note_that_a_pickle_ran():
    PICKLE_RAN.append(True)


class RunsWhenUnpickled:
    def __reduce__(self):
        return (note_that_a_pickle_ran, ())


def test_a_message_is_never_unpickled(settings_folder, guards):
    """A pickle can run code when it is read; the copy holding the folder reads only JSON."""
    import pickle

    first = take(guards, settings_folder)
    first.start_answering(window_that_comes_up([]), run_now)
    with connect(settings_folder) as stranger:
        hello_from(stranger)
        stranger.send_bytes(pickle.dumps(RunsWhenUnpickled()))
        time.sleep(0.5)

    assert PICKLE_RAN == []


@pytest.mark.skipif(ON_WINDOWS, reason="Linux and macOS: a lock file and a socket; Windows uses a pipe")
def test_the_lock_and_socket_are_the_users_alone(settings_folder, guards, own_private_folder):
    take(guards, settings_folder)
    place = single_instance._Place.for_folder(settings_folder)
    socket_path = single_instance.socket_path_for(place.key)

    assert place.lock_path.parent == settings_folder
    assert socket_path.parent == own_private_folder
    assert stat.S_IMODE(os.stat(place.lock_path).st_mode) & 0o077 == 0
    assert stat.S_IMODE(os.stat(socket_path).st_mode) & 0o077 == 0
    assert single_instance._socket_of_the_holder(place) == os.fspath(socket_path)


@pytest.mark.skipif(ON_WINDOWS, reason="Linux and macOS: a lock file and a socket; Windows uses a pipe")
def test_a_link_in_place_of_the_lock_file_is_not_followed(settings_folder, tmp_path, caplog):
    precious = tmp_path / "precious.txt"
    precious.write_text("keep me")
    (settings_folder / single_instance.LOCK_FILE_NAME).symlink_to(precious)
    told = []

    guard = single_instance.claim(settings_folder, tell_user=told.append)

    assert guard is not None and not guard.holds_the_folder
    assert told == []
    assert "opens anyway" in caplog.text
    assert precious.read_text() == "keep me"


@pytest.mark.skipif(ON_WINDOWS, reason="Linux and macOS: a lock file and a socket; Windows uses a pipe")
def test_a_lock_file_that_is_a_second_name_for_another_file_is_left_alone(settings_folder, tmp_path, caplog):
    """A hard link isn't a link O_NOFOLLOW refuses, and emptying the lock file would empty the file it is another name for."""
    precious = tmp_path / "precious.txt"
    precious.write_text("keep me")
    os.chmod(precious, 0o600)
    os.link(precious, settings_folder / single_instance.LOCK_FILE_NAME)
    told = []

    guard = single_instance.claim(settings_folder, tell_user=told.append)

    assert guard is not None and not guard.holds_the_folder
    assert told == []
    assert "opens anyway" in caplog.text
    assert precious.read_text() == "keep me"


@pytest.mark.skipif(ON_WINDOWS, reason="Linux and macOS: a lock file and a socket; Windows uses a pipe")
def test_a_lock_file_others_can_open_is_not_trusted(settings_folder, caplog):
    """Ficary makes its lock file for its user alone; one that others can open isn't of its making, and what it says about where the open copy listens can't be taken on trust."""
    lock_path = settings_folder / single_instance.LOCK_FILE_NAME
    lock_path.write_bytes(b'{"socket": "/somewhere/else.sock"}')
    os.chmod(lock_path, 0o666)
    told = []

    guard = single_instance.claim(settings_folder, tell_user=told.append)

    assert guard is not None and not guard.holds_the_folder
    assert told == []
    assert lock_path.read_bytes() == b'{"socket": "/somewhere/else.sock"}'


def test_a_pipe_another_account_made_first_never_keeps_ficary_closed(settings_folder, guards, monkeypatch, caplog):
    """If another account on the computer made the pipe first, the program at its other end isn't Ficary's to trust: Ficary opens anyway, without the hold."""
    take(guards, settings_folder)
    real_connect = single_instance._connect
    monkeypatch.setattr(single_instance, "_connect", lambda place, give_up_at: (real_connect(place, give_up_at)[0], 4242))
    asked_about = []

    def someone_elses(number):
        asked_about.append(number)
        return False

    monkeypatch.setattr(single_instance, "_runs_as_this_account", someone_elses)
    monkeypatch.setattr(single_instance, "let_it_take_the_front", lambda number: pytest.fail("leave to take the front went to another account's program"))
    told = []

    guard = single_instance.claim(settings_folder, tell_user=told.append)

    assert guard is not None and not guard.holds_the_folder
    assert asked_about == [4242]
    assert told == []
    assert "another account's" in caplog.text


@pytest.mark.skipif(not ON_WINDOWS, reason="Windows' accounts")
def test_on_windows_whose_a_program_is_comes_from_windows():
    assert single_instance._runs_as_this_account(os.getpid())
    # The System process, which no account but Windows' own runs.
    assert not single_instance._runs_as_this_account(4)


@pytest.mark.skipif(not ON_WINDOWS, reason="the Windows pipe that is the hold")
def test_on_windows_the_program_at_the_other_end_may_know_who_the_launch_is_but_never_act_as_it(settings_folder):
    """The launch's end of the pipe allows identification only, so a program that made the pipe first, whoever's it is, can't act as the launch."""
    import ctypes
    from ctypes import wintypes
    from multiprocessing.connection import PipeConnection

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    advapi32.ImpersonateNamedPipeClient.argtypes = [wintypes.HANDLE]
    advapi32.ImpersonateNamedPipeClient.restype = wintypes.BOOL
    advapi32.OpenThreadToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenThreadToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.RevertToSelf.restype = wintypes.BOOL
    kernel32.GetCurrentThread.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    token_query = 0x0008
    impersonation_level = 9
    identification = 1
    name = single_instance.pipe_name_for(single_instance.key_for(settings_folder))
    server = PipeConnection(single_instance._new_pipe(name, first=True))
    try:
        launch = single_instance.connect_to_pipe(name, time.monotonic() + 5)
        try:
            # Windows lets the other end act as the launch only once it has read from it.
            launch.send_bytes(b"{}")
            assert server.poll(5)
            assert server.recv_bytes() == b"{}"
            assert advapi32.ImpersonateNamedPipeClient(server.fileno()), ctypes.get_last_error()
            try:
                token = wintypes.HANDLE()
                assert advapi32.OpenThreadToken(kernel32.GetCurrentThread(), token_query, True, ctypes.byref(token)), ctypes.get_last_error()
                try:
                    level = ctypes.c_int()
                    size = wintypes.DWORD()
                    assert advapi32.GetTokenInformation(token, impersonation_level, ctypes.byref(level), ctypes.sizeof(level), ctypes.byref(size)), ctypes.get_last_error()
                finally:
                    kernel32.CloseHandle(token)
            finally:
                advapi32.RevertToSelf()
        finally:
            launch.close()
    finally:
        server.close()

    assert level.value == identification


@pytest.mark.skipif(ON_WINDOWS, reason="Linux and macOS: a lock file and a socket; Windows uses a pipe")
def test_a_runtime_folder_others_can_open_is_passed_over(monkeypatch, tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o755)
    temporary = Path(tempfile.mkdtemp(prefix="fst-", dir="/tmp"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(shared))
    monkeypatch.setattr(single_instance.tempfile, "gettempdir", lambda: str(temporary))
    try:
        folder = single_instance.private_folder()

        assert folder == temporary / f"ficary-{os.getuid()}"
        assert stat.S_IMODE(os.lstat(folder).st_mode) == 0o700
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


@pytest.mark.skipif(ON_WINDOWS, reason="Linux and macOS: a lock file and a socket; Windows uses a pipe")
def test_a_shared_folder_in_the_way_is_refused_and_ficary_opens_anyway(monkeypatch, settings_folder, caplog):
    temporary = Path(tempfile.mkdtemp(prefix="fst-", dir="/tmp"))
    in_the_way = temporary / f"ficary-{os.getuid()}"
    in_the_way.mkdir()
    os.chmod(in_the_way, 0o777)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.setattr(single_instance.tempfile, "gettempdir", lambda: str(temporary))
    told = []
    try:
        guard = single_instance.claim(settings_folder, tell_user=told.append)

        assert guard is not None and not guard.holds_the_folder
        assert told == []
        assert "opens anyway" in caplog.text
        assert list(in_the_way.iterdir()) == []
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


# A copy of Ficary as far as the hold goes, in a program of its own: it waits for the moment given, launches, says what came of it, and if it holds the folder keeps it for the time given.
LAUNCH = textwrap.dedent("""
    import sys, time
    from pathlib import Path
    from ficary import single_instance

    start_at = float(sys.argv[2])
    while time.time() < start_at:
        time.sleep(0.001)
    guard = single_instance.claim(Path(sys.argv[1]), tell_user=lambda answer: print("told", answer, flush=True))
    print("holding" if guard is not None else "handed over", flush=True)
    if guard is not None:
        time.sleep(float(sys.argv[3]))
""")


def launch_in_a_program_of_its_own(folder, home, *, start_at=0.0, hold_for=0.0, environment=None):
    settings = dict(os.environ)
    # Its own home: importing ficary makes its data folder there.
    settings["HOME"] = str(home)
    settings["USERPROFILE"] = str(home)
    settings.update(environment or {})
    return subprocess.Popen(
        [sys.executable, "-c", LAUNCH, str(folder), str(start_at), str(hold_for)],
        cwd=REPO_ROOT,
        env=settings,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_a_copy_that_ended_without_letting_go_leaves_the_folder_free(settings_folder, guards, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    holder = launch_in_a_program_of_its_own(settings_folder, home, hold_for=120)
    try:
        assert holder.stdout.readline().strip() == "holding"
    finally:
        holder.kill()
        holder.communicate(timeout=30)

    guard = take(guards, settings_folder)

    assert guard is not None and guard.holds_the_folder


def test_launches_at_the_same_moment_open_one_window(settings_folder, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    start_at = time.time() + 6
    launches = [launch_in_a_program_of_its_own(settings_folder, home, start_at=start_at, hold_for=4) for _ in range(4)]
    outcomes = []
    for launch in launches:
        output, errors = launch.communicate(timeout=60)
        outcomes.append(output.strip())
        assert launch.returncode == 0, errors

    assert sorted(outcomes) == ["handed over", "handed over", "handed over", "holding"]


@pytest.mark.skipif(ON_WINDOWS, reason="Linux and macOS: where the socket goes comes from the environment")
def test_launches_whose_environments_point_elsewhere_still_find_the_open_copy(settings_folder, tmp_path):
    """The socket goes where the environment says (XDG_RUNTIME_DIR, else TMPDIR), which a terminal, a desktop shortcut or sudo can set differently; the lock is in the settings folder and says where the socket is, so they still find each other."""
    home = tmp_path / "home"
    home.mkdir()
    one = make_private_folder("fse-")
    other = make_private_folder("fse-")
    try:
        holder = launch_in_a_program_of_its_own(settings_folder, home, hold_for=60, environment={"XDG_RUNTIME_DIR": str(one)})
        try:
            assert holder.stdout.readline().strip() == "holding"
            later = launch_in_a_program_of_its_own(settings_folder, home, environment={"XDG_RUNTIME_DIR": "", "TMPDIR": str(other)})
            output, errors = later.communicate(timeout=60)

            assert output.strip() == "handed over", errors
        finally:
            holder.kill()
            holder.communicate(timeout=30)
    finally:
        shutil.rmtree(one, ignore_errors=True)
        shutil.rmtree(other, ignore_errors=True)


def test_a_launch_that_hands_over_loads_no_window(monkeypatch):
    from ficary import entrypoint, gui

    opened = []
    monkeypatch.setattr(single_instance, "claim", lambda folder, **options: None)
    monkeypatch.setattr(gui, "main", lambda guard=None: opened.append(guard))

    entrypoint.main([])

    assert opened == []


def test_a_launch_that_holds_the_folder_opens_the_window_with_its_hold(monkeypatch):
    from ficary import entrypoint, gui, portable

    held = single_instance.Guard.holding_nothing()
    asked_for = []
    opened = []

    def claim(folder, **options):
        asked_for.append(folder)
        return held

    monkeypatch.setattr(single_instance, "claim", claim)
    monkeypatch.setattr(gui, "main", lambda guard=None: opened.append(guard))

    entrypoint.main([])

    assert asked_for == [portable.portable_root()]
    assert opened == [held]


def test_a_command_line_run_takes_no_hold(monkeypatch):
    from ficary import cli, entrypoint

    def no_hold(*arguments, **options):
        raise AssertionError("a command-line run took the hold")

    ran = []
    monkeypatch.setattr(single_instance, "claim", no_hold)
    monkeypatch.setattr(cli, "main", lambda arguments: ran.append(arguments))

    entrypoint.main(["--version"])

    assert ran == [["--version"]]


def test_the_hold_is_let_go_when_the_window_cannot_load(monkeypatch):
    from ficary import cli, entrypoint

    class Held:
        released = False

        def release(self):
            self.released = True

    held = Held()
    monkeypatch.setattr(single_instance, "claim", lambda folder, **options: held)
    monkeypatch.setitem(sys.modules, "ficary.gui", None)
    monkeypatch.setattr(cli, "main", lambda arguments: None)

    entrypoint.main([])

    assert held.released


@pytest.mark.skipif(ON_WINDOWS, reason="on Windows the window last in front comes up, which the stand-in tests check in programs of their own")
def test_bring_to_front_restores_a_minimized_or_hidden_main_window(wx_app):
    import wx

    frame = wx.Frame(None, title="Bring to front")
    try:
        frame.Show()
        frame.Iconize(True)
        frame.Hide()

        answer = single_instance.bring_to_front(frame)

        assert answer == SHOWN
        assert frame.IsShown()
        assert not frame.IsIconized()
    finally:
        frame.Destroy()


def test_bring_to_front_of_a_window_that_has_gone_answers_closing(wx_app):
    import wx

    from tests.test_tabs import run_event_loop

    frame = wx.Frame(None, title="Gone")
    frame.Destroy()
    run_event_loop(0.2)

    assert single_instance.bring_to_front(frame) == CLOSING


def test_the_main_window_answers_a_second_launch_and_lets_go_when_it_closes(wx_app, monkeypatch, guards):
    """gui.main with the real main window: while it is open a second launch brings it up and opens nothing; once it has closed the folder is free."""
    import wx

    from ficary import gui, portable
    from tests.test_tabs import run_event_loop

    folder = portable.portable_root()
    told = []
    guard = single_instance.claim(folder, tell_user=told.append)
    assert guard is not None
    seen = {}

    class OneRun:
        """Stands in for the wx.App that main() makes: its main loop starts Ficary a second time while the window is open, then closes the window."""

        def MainLoop(self):
            frame = next(window for window in reversed(wx.GetTopLevelWindows()) if isinstance(window, gui.MainFrame))
            frame.Hide()
            outcome = {}
            second = threading.Thread(target=lambda: outcome.update(guard=single_instance.claim(folder, tell_user=told.append)))
            second.start()
            ends = time.monotonic() + 30
            while second.is_alive() and time.monotonic() < ends:
                run_event_loop(0.1)
            seen["second launch"] = outcome.get("guard", "never finished")
            seen["window shown"] = frame.IsShown()
            seen["held while open"] = guard.holds_the_folder
            frame.Destroy()
            run_event_loop(0.3)

    monkeypatch.setattr(gui.wx, "App", OneRun)
    if ON_WINDOWS:
        # Whether Windows lets this test's window in front is the stand-in tests' business; this one is about main()'s part.
        monkeypatch.setattr(single_instance, "_front_on_windows", lambda frame: single_instance._restore(frame) or True)

    gui.main(guard)

    assert seen == {"second launch": None, "window shown": True, "held while open": True}
    assert told == []
    assert not guard.holds_the_folder
    assert take(guards, folder) is not None


def test_the_hold_is_let_go_before_ficary_starts_again_after_a_language_change(monkeypatch):
    from ficary import gui, self_update

    happened = []

    class Held:
        def start_answering(self, bring_up, run_on_window_thread):
            happened.append("answering")

        def release(self):
            happened.append("let go")

    class NoLoop:
        def MainLoop(self):
            happened.append("window closed")

    class NoWindow:
        def Show(self):
            pass

    monkeypatch.setattr(gui.wx, "App", NoLoop)
    monkeypatch.setattr(gui, "MainFrame", NoWindow)
    monkeypatch.setattr(gui, "_start_again_after_close", True)
    monkeypatch.setattr(self_update, "restart", lambda command=None: happened.append("started again"))

    gui.main(Held())

    assert happened == ["answering", "window closed", "let go", "started again"]


def test_the_hold_is_let_go_when_the_main_window_fails_to_open(monkeypatch):
    """The program can go on a while after its window failed to open, with jobs still ending; held all that time, every launch would be sent to a window that will never show."""
    from ficary import gui, self_update

    happened = []

    class Held:
        def start_answering(self, bring_up, run_on_window_thread):
            happened.append("answering")

        def release(self):
            happened.append("let go")

    class NoLoop:
        def MainLoop(self):
            happened.append("window closed")

    def window_that_fails():
        raise RuntimeError("the window's own trouble")

    monkeypatch.setattr(gui.wx, "App", NoLoop)
    monkeypatch.setattr(gui, "MainFrame", window_that_fails)
    monkeypatch.setattr(gui, "_start_again_after_close", True)
    monkeypatch.setattr(self_update, "restart", lambda command=None: happened.append("started again"))

    with pytest.raises(RuntimeError):
        gui.main(Held())

    assert happened == ["let go"]


def test_the_hold_is_let_go_when_loading_the_window_fails_some_other_way(monkeypatch):
    from ficary import entrypoint

    class Held:
        released = False

        def release(self):
            self.released = True

    class WindowCodeThatFails:
        def __getattr__(self, name):
            raise RuntimeError("the window's code failed to load")

    held = Held()
    monkeypatch.setattr(single_instance, "claim", lambda folder, **options: held)
    monkeypatch.setitem(sys.modules, "ficary.gui", WindowCodeThatFails())

    with pytest.raises(RuntimeError):
        entrypoint.main([])

    assert held.released


# Starts a program and ends at once, so that program's parent isn't the test's own program, which has the front: as with Ficary started from the desktop long ago.
BY_WAY_OF_ANOTHER_PROGRAM = "import subprocess, sys; started = subprocess.Popen(sys.argv[1:], stdout=sys.stdout, stderr=sys.stderr); print('started', started.pid, flush=True)"


class StandIn:
    """tests/second_launch_window.py run as a program of its own, its lines read as they come."""

    def __init__(self, folder, *options, by_way_of_another_program=False):
        command = [sys.executable, str(STAND_IN), str(folder), str(os.getpid()), *options]
        if by_way_of_another_program:
            command = [sys.executable, "-c", BY_WAY_OF_ANOTHER_PROGRAM, *command]
        self.process = subprocess.Popen(command, cwd=REPO_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        # The stand-in's own number; started by way of another program, that program says it.
        self.process_number = None if by_way_of_another_program else self.process.pid
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            line = line.strip()
            if line.startswith("started "):
                self.process_number = int(line.split()[1])
                continue
            self.lines.put(line)

    def next_line(self, seconds):
        """Its next line, pumping this program's own window meanwhile; fails after ``seconds``."""
        from tests.test_tabs import run_event_loop

        ends = time.monotonic() + seconds
        while time.monotonic() < ends:
            try:
                return self.lines.get_nowait()
            except queue.Empty:
                run_event_loop(0.05)
        raise AssertionError(f"the stand-in said nothing for {seconds} seconds")

    def end(self):
        if self.process_number is not None and self.process_number != self.process.pid:
            try:
                os.kill(self.process_number, signal.SIGTERM)
            except OSError:
                pass
        self.process.kill()
        self.process.wait(30)


def put_in_front_from_this_program(window):
    """Put this program's ``window`` in front whatever is in front now, as a person clicking on it would. Windows lets a program put its window in front while it shares the input of the program in front, which is how test tools do it."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    in_front = user32.GetForegroundWindow()
    own_thread = kernel32.GetCurrentThreadId()
    their_thread = user32.GetWindowThreadProcessId(in_front, None) if in_front else 0
    shared = bool(their_thread and their_thread != own_thread and user32.AttachThreadInput(own_thread, their_thread, True))
    try:
        user32.BringWindowToTop(window)
        user32.SetForegroundWindow(window)
    finally:
        if shared:
            user32.AttachThreadInput(own_thread, their_thread, False)


def windows_front_test(wx_app, tmp_path, *options, launch_options=(), by_way_of_another_program=False):
    """Start the stand-in with ``options``, put a window of this program's own in front with a key press of its own, start a second stand-in with ``launch_options``, and return what each said, the window numbers and what was in front after."""
    import ctypes
    from ctypes import wintypes

    import wx

    from tests.test_tabs import run_event_loop

    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    settings = tmp_path / "settings"
    settings.mkdir()
    first = StandIn(settings, *options, by_way_of_another_program=by_way_of_another_program)
    own = wx.Frame(None, title="Something else in front")
    try:
        holding = first.next_line(60)
        assert holding.startswith("holding"), holding
        _word, _process_number, main_window, own_window, dialog_window = holding.split()
        # Something else in front, as when Ficary is started from the desktop: this program's own window, and a key press of its own, so that Windows' rule about who had the last input applies.
        own.Show()
        own.Raise()
        put_in_front_from_this_program(own.GetHandle())
        run_event_loop(0.5)
        keys = wx.UIActionSimulator()
        keys.KeyDown(wx.WXK_SHIFT)
        keys.KeyUp(wx.WXK_SHIFT)
        run_event_loop(0.5)
        in_front_before = user32.GetForegroundWindow()
        print(f"in front before: {in_front_before} (this program's window {own.GetHandle()})")
        assert in_front_before == own.GetHandle(), "the test couldn't put its own window in front"
        second = StandIn(settings, *launch_options)
        try:
            second_said = second.next_line(60)
            second.process.wait(30)
        finally:
            if second.process.poll() is None:
                second.end()
        print(f"the second launch said {second_said!r} and ended with {second.process.returncode}")
        first_said = first.next_line(30)
        print(f"the first said {first_said!r}")
        in_front_after = None
        ends = time.monotonic() + 3
        while time.monotonic() < ends:
            in_front_after = user32.GetForegroundWindow()
            if in_front_after != own.GetHandle():
                break
            run_event_loop(0.1)
        print(f"in front after: {in_front_after} (main {main_window}, a window of its own {own_window}, dialog {dialog_window})")
        return {
            "second said": second_said,
            "second ended with": second.process.returncode,
            "first said": first_said,
            "main window": int(main_window),
            "own window": int(own_window),
            "dialog window": int(dialog_window),
            "in front after": in_front_after,
            "main minimized after": bool(user32.IsIconic(int(main_window))),
        }
    finally:
        # Destroy() only marks a top-level window to be deleted when the event loop is next idle, and the tests after the last of these run none: the window was still there when the program ended, and wx's own cleanup at the end then crashed on it on some Windows machines (an access violation in wxWindow::MSWHandleMessage, exit code 1, 2026-12-11). So it goes now.
        own.Destroy()
        deadline = time.monotonic() + 5
        while own and time.monotonic() < deadline:
            run_event_loop(0.05)
        first.end()


@pytest.mark.skipif(not ON_WINDOWS, reason="Windows' own rules about which program may take the front: the Windows checks")
@pytest.mark.parametrize("started_by", ["the test", "another program"])
def test_on_windows_a_second_launch_brings_a_minimized_window_to_the_front(wx_app, tmp_path, started_by):
    """Started by another program that has gone, the open copy has no leave of its own to take the front, as when it was started from the desktop long ago; the launch's leave is what lets it."""
    seen = windows_front_test(wx_app, tmp_path, "--minimize", by_way_of_another_program=started_by == "another program")

    assert seen["second said"] == "handed over"
    assert seen["second ended with"] == 0
    assert seen["first said"] == "brought up shown"
    assert seen["in front after"] == seen["main window"]
    assert not seen["main minimized after"]


@pytest.mark.skipif(not ON_WINDOWS, reason="Windows' own rules about which program may take the front: the Windows checks")
def test_on_windows_the_window_last_in_front_comes_up_a_window_of_its_own_too(wx_app, tmp_path):
    """Add Story is a window of its own beside the main window, as the reader was until it became a tab (2026-12-05); launched again from it, Ficary comes back to it."""
    seen = windows_front_test(wx_app, tmp_path, "--own-window")

    assert seen["second said"] == "handed over"
    assert seen["first said"] == "brought up shown"
    assert seen["in front after"] == seen["own window"]


@pytest.mark.skipif(not ON_WINDOWS, reason="Windows' own rules about which program may take the front: the Windows checks")
def test_on_windows_a_dialog_hidden_with_its_minimized_window_comes_back_in_front(wx_app, tmp_path):
    """Windows+D with Preferences open minimizes the main window and hides the dialog with it; starting Ficary again brings back the dialog, where the keys go, not the main window it switches off."""
    seen = windows_front_test(wx_app, tmp_path, "--dialog", "--minimize")

    assert seen["second said"] == "handed over"
    assert seen["first said"] == "brought up shown"
    assert seen["in front after"] == seen["dialog window"]
    assert not seen["main minimized after"]


@pytest.mark.skipif(not ON_WINDOWS, reason="Windows' own rules about which program may take the front: the Windows checks")
def test_on_windows_a_window_windows_keeps_back_is_put_in_front_by_the_launch(wx_app, tmp_path):
    seen = windows_front_test(wx_app, tmp_path, "--refuse-front")

    assert seen["first said"] == "brought up kept back"
    assert seen["second said"] == "handed over"
    assert seen["in front after"] == seen["main window"]


@pytest.mark.skipif(not ON_WINDOWS, reason="Windows' own rules about which program may take the front: the Windows checks")
def test_on_windows_a_launch_that_gives_no_leave_still_brings_the_window_up(wx_app, tmp_path):
    """Without the launch's leave, Windows should keep the open copy back (it then says brought up kept back), and the launch, which the user has just started, puts the window in front itself."""
    seen = windows_front_test(wx_app, tmp_path, by_way_of_another_program=True, launch_options=("--no-grant",))
    print(f"without the launch's leave, the open copy said {seen['first said']!r}")

    assert seen["first said"] in ("brought up shown", "brought up kept back")
    assert seen["second said"] == "handed over"
    assert seen["in front after"] == seen["main window"]


@pytest.mark.skipif(not ON_WINDOWS, reason="the Windows pipe that is the hold")
def test_on_windows_a_second_hold_on_the_pipe_is_refused(settings_folder, guards):
    take(guards, settings_folder)
    name = single_instance.pipe_name_for(single_instance.key_for(settings_folder))

    with pytest.raises(PermissionError):
        single_instance._new_pipe(name, first=True)


@pytest.mark.skipif(not ON_WINDOWS, reason="the Windows pipe that is the hold")
def test_on_windows_only_this_account_may_open_the_pipe(settings_folder, guards):
    """Windows' default lets every account read a pipe; the hold's lets in this account alone."""
    import ctypes
    from ctypes import wintypes

    guard = take(guards, settings_folder)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    get_security = advapi32.GetSecurityInfo
    get_security.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    get_security.restype = wintypes.DWORD
    to_text = advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW
    to_text.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)]
    to_text.restype = wintypes.BOOL
    kernel_object = 6
    access_list = 4
    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    error = get_security(guard._pipe_handle, kernel_object, access_list, None, None, ctypes.byref(dacl), None, ctypes.byref(descriptor))
    assert error == 0, f"GetSecurityInfo failed with {error}"
    text = ctypes.c_void_p()
    try:
        assert to_text(descriptor, 1, access_list, ctypes.byref(text), None), ctypes.get_last_error()
        written = ctypes.wstring_at(text.value)
    finally:
        kernel32.LocalFree(descriptor)
        if text.value:
            kernel32.LocalFree(text)
    print(f"the pipe's access list: {written}")
    entries = re.findall(r"\(([^)]*)\)", written)

    assert written.startswith("D:P")
    assert [full_security_id(entry.split(";")[5]) for entry in entries] == [single_instance._this_users_sid()]


def full_security_id(text):
    """A security id as S-1-..., whether written so or as one of Windows' short names for one: LA, say, is the computer's own Administrator, which the Windows checks run as."""
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    to_id = advapi32.ConvertStringSidToSidW
    to_id.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    to_id.restype = wintypes.BOOL
    to_text = advapi32.ConvertSidToStringSidW
    to_text.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    to_text.restype = wintypes.BOOL
    security_id = ctypes.c_void_p()
    assert to_id(text, ctypes.byref(security_id)), ctypes.get_last_error()
    try:
        written = ctypes.c_void_p()
        assert to_text(security_id, ctypes.byref(written)), ctypes.get_last_error()
        try:
            return ctypes.wstring_at(written.value)
        finally:
            kernel32.LocalFree(written)
    finally:
        kernel32.LocalFree(security_id)
