"""One Ficary window per settings folder: starting Ficary while it is open brings the open window to the front instead of opening a second copy.

Two copies on one settings folder write over each other's settings and library index, and fight over the log file: Windows won't let one start a new log while the other has it open, which filled the status pane with tracebacks (2026-12-05). So the first copy to open holds its settings folder until its window closes, and a later launch asks it to come to the front and then ends.

This follows Chromium, calibre and Thonny, read before it was written, and a review panel's first round:

* The hold is something the system lets go of when a program ends, however it ends, so a crash never leaves the folder held. On Windows it is a named pipe made as the first of its name, which only this user may open and only programs on this computer may reach. On Linux and macOS it is a locked file in the settings folder itself, so every launch of the install finds the same one whatever its environment, and the file says where the copy holding it listens: a Unix socket in a folder only this user can open.
* The copy holding the folder answers on that pipe or socket. On Windows the launch asks Windows which program that is and lets it take the front, as Chromium does; otherwise Windows only flashes its taskbar button. If Windows still keeps it back, the launch, which the user has just started, puts its window in front itself.
* The hold is keyed by the settings folder and the user, so two installs with their own folders, or two accounts, still open side by side. A command-line run takes no hold: arguments mean the CLI.
* Messages are short JSON lines, read as bytes and never unpickled. Every wait has a deadline, and a launch gives up within :data:`GIVE_UP_AFTER_S` all told.
* Anything unexpected while checking opens Ficary anyway. A second copy is a nuisance; Ficary not opening at all is worse. A message that isn't one counts as no answer, not as leave to open.
* The window lets go when it closes, not when the program ends. The program can take a while to end after its window has gone, and a launch then should open a new window, not wait for the old program.

The window side is :func:`bring_to_front`, run on the window's thread; nothing else here needs wx, so a launch that hands over ends without loading it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# What the copy holding the folder answers a launch that asks it to come up.
# Its window came to the front.
SHOWN = "shown"
# It is still opening, and its window will show by itself.
STARTING = "starting"
# Its window has closed and the program is ending: the launch tries again, then opens its own window.
CLOSING = "closing"
# Its window didn't come up in time: it is stuck or very busy.
BUSY = "busy"
# Its window came up, but Windows kept it from the front; the launch can still put it there.
KEPT_BACK = "kept back"
ANSWERS = (SHOWN, STARTING, CLOSING, BUSY, KEPT_BACK)

# The version of the conversation below, in the copy's hello.
PROTOCOL = 1
# The longest message either side reads. Every real one is under 100 bytes.
MAX_MESSAGE_BYTES = 4096
# How long the copy holding the folder waits for a launch to ask once it has said hello.
REQUEST_WAIT_S = 5.0
# How long the copy holding the folder gives its window to come up before answering BUSY.
SHOW_WAIT_S = 20.0
# How long a launch has from its first try to giving up, every wait included: the window's own time and a little more.
GIVE_UP_AFTER_S = SHOW_WAIT_S + 5.0
# The longest a launch waits to connect, within that.
CONNECT_WAIT_S = 2.0
# Linux and macOS: the longest a message takes to send. Each is a few dozen bytes, so this only runs out when the other side has stopped. A Windows pipe takes a message this size into its buffer at once.
SEND_WAIT_S = 2.0
# How often a launch tries again while the copy holding the folder is closing or can't be reached.
TRY_AGAIN_EVERY_S = 0.25
# How often the listener looks up from waiting to see whether the hold has been let go.
LISTENER_STOP_CHECK_S = 0.5
# How often an answer looks up from waiting for the same reason.
ANSWER_STOP_CHECK_S = 0.1
# How long letting go of the hold waits for the listener and the answers to stop.
LET_GO_WAIT_S = 2.0
# Windows: how long a launch waits for the open copy's window to reach the front once it has put it there. Windows brings another program's window when that program next reads its messages, a moment later.
FRONT_WAIT_S = 2.0
# How often it looks meanwhile.
FRONT_CHECK_EVERY_S = 0.05
# Linux and macOS: the lock file, in the settings folder.
LOCK_FILE_NAME = "ficary.lock"

# Windows' pipe settings, as multiprocessing makes its own pipes, plus one: only programs on this computer may connect.
_PIPE_BUFFER_BYTES = 8192
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
# Windows' flags for how far the program at the other end of a pipe may go as the program connecting: to know who it is, and no further.
_SECURITY_SQOS_PRESENT = 0x00100000
_SECURITY_IDENTIFICATION = 0x00010000
# A Unix socket's path has to fit in about 104 bytes on macOS and 108 on Linux.
_LONGEST_SOCKET_PATH = 100
# The highest process number Windows hands out is well below this; it is also AllowSetForegroundWindow's "any program".
_NO_SUCH_PROCESS = 0xFFFFFFFF


class Guard:
    """This copy's hold on its settings folder, from when it was taken until :meth:`release`.

    It answers later launches from the moment it is taken; until :meth:`start_answering` names the window, they are told the window is still opening.
    """

    def __init__(self, *, pipe_name: str = "", pipe_handle=None, pipe_security=None, lock_descriptor: Optional[int] = None, listening_socket=None, socket_path: Optional[Path] = None):
        self._pipe_name = pipe_name
        self._pipe_handle = pipe_handle
        self._pipe_security = pipe_security
        self._lock_descriptor = lock_descriptor
        self._listening_socket = listening_socket
        self._socket_path = socket_path
        self._bring_up: Optional[Callable[[], str]] = None
        self._run_on_window_thread: Optional[Callable[[Callable[[], None]], None]] = None
        self._released = threading.Event()
        # Guards the two sets below and the moment of letting go, so no launch starts waiting on a window that has just gone.
        self._lock = threading.Lock()
        # The waits of launches the window hasn't answered yet, woken when the hold is let go.
        self._waits: set[threading.Event] = set()
        # The threads answering launches, waited for when the hold is let go: on Windows each holds a copy of the pipe, and so its name.
        self._answer_threads: set[threading.Thread] = set()
        self._listener: Optional[threading.Thread] = None

    @classmethod
    def holding_nothing(cls) -> "Guard":
        """A guard for a copy that couldn't check for another one and opens anyway: it answers nobody and has nothing to let go of."""
        guard = cls()
        guard._released.set()
        return guard

    @property
    def holds_the_folder(self) -> bool:
        """Whether this copy still holds its settings folder."""
        return not self._released.is_set()

    def start_answering(self, bring_up: Callable[[], str], run_on_window_thread: Callable[[Callable[[], None]], None]) -> None:
        """Answer later launches by bringing the window up.

        ``bring_up`` brings the window to the front and returns one of the answers: :data:`SHOWN`, :data:`CLOSING` or :data:`KEPT_BACK`. It is handed to ``run_on_window_thread`` (``wx.CallAfter``) to run on the window's thread.
        """
        self._run_on_window_thread = run_on_window_thread
        self._bring_up = bring_up

    def release(self) -> None:
        """Let go of the settings folder, so a launch from now on opens a window of its own. Safe to call more than once."""
        with self._lock:
            if self._released.is_set():
                return
            self._released.set()
            waits = list(self._waits)
            threads = [self._listener, *self._answer_threads]
        # Launches still waiting on the window are told it is closing, so they try again and open their own.
        for wait in waits:
            wait.set()
        give_up_at = time.monotonic() + LET_GO_WAIT_S
        for thread in threads:
            if thread is None or thread is threading.current_thread():
                continue
            thread.join(max(0.0, give_up_at - time.monotonic()))
        # The socket goes before the lock, so a copy that takes the lock next never has its new socket removed by this one.
        if self._listening_socket is not None:
            try:
                self._listening_socket.close()
            except OSError:
                pass
        if self._socket_path is not None:
            try:
                self._socket_path.unlink()
            except OSError:
                pass
        if self._lock_descriptor is not None:
            try:
                os.close(self._lock_descriptor)
            except OSError:
                pass
            self._lock_descriptor = None
        # The pipe's security is used for every copy of it the listener makes, so it is freed only once the listener has stopped.
        if self._pipe_security is not None and not (self._listener is not None and self._listener.is_alive()):
            self._pipe_security.free()
            self._pipe_security = None

    def _start_listening(self) -> None:
        """Start answering on the pipe or socket, on a thread of its own that ends when the hold is let go."""
        if self._pipe_handle is not None:
            target = self._listen_on_pipe
        else:
            target = self._listen_on_socket
        self._listener = threading.Thread(target=target, name="ficary-second-launch-listener", daemon=True)
        self._listener.start()

    def _listen_on_pipe(self) -> None:
        """Windows: wait for launches on the pipe, keeping one copy of it free for the next launch, which is what keeps its name held."""
        from multiprocessing.connection import PipeConnection

        waiting = self._pipe_handle
        while True:
            try:
                connected = _wait_for_a_launch_on(waiting, self._released)
            except OSError:
                logger.warning("Ficary stopped listening for another launch of itself, so starting it again now may open a second copy.", exc_info=True)
                connected = False
            if not connected:
                _close_handle(waiting)
                return
            try:
                next_waiting = _new_pipe(self._pipe_name, first=False, security=self._pipe_security)
            except OSError:
                # Without a free copy the name goes once this launch is answered, and a later launch opens a second copy. Not expected to happen.
                logger.warning("Ficary can't keep listening for another launch of itself, so starting it again now may open a second copy.", exc_info=True)
                next_waiting = None
            self._answer_on_a_thread(_PipeChannel(PipeConnection(waiting)))
            if next_waiting is None:
                return
            waiting = next_waiting

    def _listen_on_socket(self) -> None:
        """Linux and macOS: wait for launches on the socket, looking up now and then to see whether the hold has been let go."""
        import socket

        listening = self._listening_socket
        listening.settimeout(LISTENER_STOP_CHECK_S)
        while not self._released.is_set():
            try:
                accepted, _address = listening.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._released.is_set():
                    return
                logger.debug("Waiting for another launch of Ficary failed for a moment", exc_info=True)
                time.sleep(LISTENER_STOP_CHECK_S)
                continue
            self._answer_on_a_thread(_SocketChannel(accepted))

    def _answer_on_a_thread(self, channel) -> None:
        """Answer one launch on a thread of its own, so a launch that never asks holds up none after it."""
        thread = threading.Thread(target=self._answer, args=(channel,), name="ficary-second-launch-answer", daemon=True)
        with self._lock:
            if self._released.is_set():
                channel.close()
                return
            self._answer_threads.add(thread)
            thread.start()

    def _answer(self, channel) -> None:
        """Say hello, then answer the launch's ask; stops waiting as soon as the hold is let go."""
        try:
            with channel:
                channel.send({"ficary": PROTOCOL})
                request = channel.receive(time.monotonic() + REQUEST_WAIT_S, stop=self._released)
                if request is None or request.get("ask") != "show":
                    return
                answer = self._bring_up_for_a_launch()
                channel.send({"answer": answer})
        except (OSError, EOFError, ValueError):
            logger.debug("A launch of Ficary went before it could be answered", exc_info=True)
        finally:
            with self._lock:
                self._answer_threads.discard(threading.current_thread())

    def _bring_up_for_a_launch(self) -> str:
        """Bring the window up on its own thread and wait for it, up to :data:`SHOW_WAIT_S`; returns the answer for the launch."""
        bring_up = self._bring_up
        run_on_window_thread = self._run_on_window_thread
        if bring_up is None or run_on_window_thread is None:
            return STARTING
        finished = threading.Event()
        outcome = {"answer": BUSY}

        def on_window_thread() -> None:
            try:
                answer = bring_up()
                outcome["answer"] = answer if answer in ANSWERS else SHOWN
            except Exception:
                logger.warning("Bringing the window up for another launch of Ficary failed", exc_info=True)
            finally:
                finished.set()

        # Checked and noted together, under the lock letting go takes, so a hold let go of in between can't leave this waiting on a window that has gone.
        with self._lock:
            if self._released.is_set():
                return CLOSING
            self._waits.add(finished)
        try:
            try:
                run_on_window_thread(on_window_thread)
            except Exception:
                # wx has no app any more: the window has gone.
                logger.debug("The window couldn't be asked to come up", exc_info=True)
                return CLOSING
            finished.wait(SHOW_WAIT_S)
        finally:
            with self._lock:
                self._waits.discard(finished)
        if self._released.is_set() and outcome["answer"] == BUSY:
            return CLOSING
        return outcome["answer"]


class _SocketChannel:
    """Linux and macOS: one conversation on a Unix socket, a JSON message to a line. Every wait has a deadline, so a line left half-sent can't hold anyone up."""

    def __init__(self, connected_socket):
        self._socket = connected_socket
        self._received = b""

    def send_bytes(self, data: bytes, deadline: Optional[float] = None) -> None:
        """Send one line, waiting up to :data:`SEND_WAIT_S` and no later than ``deadline``."""
        wait_s = SEND_WAIT_S
        if deadline is not None:
            wait_s = max(0.01, min(wait_s, deadline - time.monotonic()))
        self._socket.settimeout(wait_s)
        self._socket.sendall(data + b"\n")

    def send(self, message: dict, deadline: Optional[float] = None) -> None:
        self.send_bytes(_encode(message), deadline)

    def receive(self, deadline: float, stop: Optional[threading.Event] = None) -> Optional[dict]:
        """The next message; None when ``deadline`` (a time.monotonic() time) passes or ``stop`` is set first. Raises EOFError when the other side has gone, ValueError for a line that isn't a message."""
        import socket

        while True:
            line_end = self._received.find(b"\n")
            if line_end >= 0:
                line = self._received[:line_end]
                self._received = self._received[line_end + 1:]
                return _decode(line)
            if len(self._received) > MAX_MESSAGE_BYTES:
                raise ValueError("a message longer than any of Ficary's")
            remaining = deadline - time.monotonic()
            if remaining <= 0 or (stop is not None and stop.is_set()):
                return None
            self._socket.settimeout(min(remaining, ANSWER_STOP_CHECK_S))
            try:
                chunk = self._socket.recv(MAX_MESSAGE_BYTES)
            except socket.timeout:
                continue
            if not chunk:
                raise EOFError("the other side went")
            self._received += chunk

    def close(self) -> None:
        try:
            self._socket.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        self.close()


class _PipeChannel:
    """Windows: one conversation on a copy of the pipe, a JSON message to a pipe message. The pipe delivers messages whole, so only the waits need deadlines."""

    def __init__(self, connection):
        self._connection = connection

    def send_bytes(self, data: bytes, deadline: Optional[float] = None) -> None:
        """Send one message. The pipe takes a message this size into its buffer at once, so there is nothing to wait for."""
        self._connection.send_bytes(data)

    def send(self, message: dict, deadline: Optional[float] = None) -> None:
        self.send_bytes(_encode(message), deadline)

    def receive(self, deadline: float, stop: Optional[threading.Event] = None) -> Optional[dict]:
        """As :meth:`_SocketChannel.receive`."""
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or (stop is not None and stop.is_set()):
                return None
            if self._connection.poll(min(remaining, ANSWER_STOP_CHECK_S)):
                return _decode(self._connection.recv_bytes(MAX_MESSAGE_BYTES))

    def handle(self) -> int:
        return self._connection.fileno()

    def close(self) -> None:
        try:
            self._connection.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        self.close()


class _Place:
    """Where the hold on one settings folder lives: on Windows the pipe's name, on Linux and macOS the lock file in the folder."""

    def __init__(self, key: str, *, pipe_name: str = "", lock_path: Optional[Path] = None):
        self.key = key
        self.pipe_name = pipe_name
        self.lock_path = lock_path

    @classmethod
    def for_folder(cls, settings_folder: Path) -> "_Place":
        key = key_for(settings_folder)
        if sys.platform == "win32":
            return cls(key, pipe_name=pipe_name_for(key))
        return cls(key, lock_path=Path(settings_folder) / LOCK_FILE_NAME)


def claim(settings_folder: Path, *, tell_user: Optional[Callable[[Optional[str]], None]] = None) -> Optional[Guard]:
    """Hold ``settings_folder`` for this copy of Ficary, or hand the launch to the copy that holds it.

    Returns the :class:`Guard` when this copy is to open its window, and None when it is to end: the open copy came to the front or is about to, or ``tell_user`` (a message box by default) was called with the last answer, or None when the open copy couldn't be reached, to say why no window opened. Takes at most :data:`GIVE_UP_AFTER_S`.
    """
    say_why = tell_user or tell_user_why_no_window_opened
    try:
        place = _Place.for_folder(settings_folder)
    except Exception:
        logger.warning("Ficary couldn't check whether it is already open, so it opens anyway.", exc_info=True)
        return Guard.holding_nothing()
    give_up_at = time.monotonic() + GIVE_UP_AFTER_S
    answer: Optional[str] = None
    while True:
        try:
            guard = _take(place)
        except Exception as trouble:
            logger.warning("Ficary couldn't check whether it is already open (%s), so it opens anyway.", trouble)
            return Guard.holding_nothing()
        if guard is not None:
            return guard
        try:
            answer = _ask_to_come_up(place, give_up_at)
        except Exception as trouble:
            logger.warning("Ficary couldn't ask its open copy to come to the front (%s), so it opens anyway.", trouble, exc_info=True)
            return Guard.holding_nothing()
        if answer in (SHOWN, STARTING):
            return None
        # Stuck or very busy: asking again won't help.
        if answer == BUSY:
            break
        # Closing, or not answering yet: try again until it has gone, for a while.
        remaining = give_up_at - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(TRY_AGAIN_EVERY_S, remaining))
    try:
        say_why(answer)
    except Exception:
        logger.warning("Ficary couldn't say why no window opened", exc_info=True)
    return None


def key_for(settings_folder: Path) -> str:
    """A short name for this user's hold on ``settings_folder``; the same folder, however it is written, gives the same name."""
    try:
        folder = Path(settings_folder).resolve()
    except OSError:
        folder = Path(settings_folder).absolute()
    folder_text = os.path.normcase(str(folder))
    user = _user_name()
    identity = f"{user}\n{folder_text}".encode("utf-8", "surrogatepass")
    return hashlib.sha256(identity).hexdigest()[:20]


def _user_name() -> str:
    """Who is running Ficary, as the system has it rather than as the environment says: the account's security id on Windows, the user number elsewhere. Windows' pipe names are shared by every account on the computer."""
    if sys.platform != "win32":
        return str(os.getuid())
    try:
        return _this_users_sid()
    except (OSError, AttributeError, ValueError):
        logger.debug("Windows didn't say who is running Ficary; going by the account name", exc_info=True)
    try:
        return os.getlogin().lower()
    except OSError:
        return os.environ.get("USERNAME", "").lower()


def _take(place: _Place) -> Optional[Guard]:
    """Take the hold at ``place`` and start answering on it; None when another copy has it. Raises OSError when it can't be checked at all."""
    if sys.platform == "win32":
        return _take_pipe(place)
    return _take_lock(place)


def pipe_name_for(key: str) -> str:
    """The name of the Windows pipe that is the hold."""
    return rf"\\.\pipe\ficary-{key}"


def _take_pipe(place: _Place) -> Optional[Guard]:
    """Windows: make the pipe as the first of its name; None when another copy made it."""
    security = _security_for_this_user_only()
    try:
        handle = _new_pipe(place.pipe_name, first=True, security=security)
    except PermissionError:
        if security is not None:
            security.free()
        return None
    except BaseException:
        if security is not None:
            security.free()
        raise
    guard = Guard(pipe_name=place.pipe_name, pipe_handle=handle, pipe_security=security)
    guard._start_listening()
    return guard


def _new_pipe(name: str, *, first: bool, security=None):
    """Make one copy of the Windows pipe ``name``. The first is made only if no program has one yet, which is what makes it a hold: otherwise PermissionError."""
    import _winapi
    import ctypes
    from ctypes import wintypes

    open_mode = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
    if first:
        open_mode |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
    pipe_mode = _winapi.PIPE_TYPE_MESSAGE | _winapi.PIPE_READMODE_MESSAGE | _winapi.PIPE_WAIT | _PIPE_REJECT_REMOTE_CLIENTS
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel32.CreateNamedPipeW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    create.restype = wintypes.HANDLE
    attributes = security.address() if security is not None else None
    handle = create(name, open_mode, pipe_mode, _winapi.PIPE_UNLIMITED_INSTANCES, _PIPE_BUFFER_BYTES, _PIPE_BUFFER_BYTES, 0, attributes)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


class _PipeSecurity:
    """Security for the pipe that lets only this user's programs open it, kept until the hold is let go."""

    def __init__(self, attributes, descriptor):
        self._attributes = attributes
        self._descriptor = descriptor

    def address(self) -> int:
        import ctypes

        return ctypes.addressof(self._attributes)

    def free(self) -> None:
        import ctypes

        if self._descriptor:
            ctypes.WinDLL("kernel32").LocalFree(ctypes.c_void_p(self._descriptor))
            self._descriptor = None


def _security_for_this_user_only() -> Optional[_PipeSecurity]:
    """The pipe's security, letting only this user's programs open it; None (Windows' default, which lets other users read it) when it can't be made."""
    try:
        import ctypes
        from ctypes import wintypes

        class SecurityAttributes(ctypes.Structure):
            _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", wintypes.BOOL)]

        user = _this_users_sid()
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        convert = advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW
        convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)]
        convert.restype = wintypes.BOOL
        descriptor = ctypes.c_void_p()
        # Full access for this user and nobody else; P keeps anything inherited out.
        if not convert(f"D:P(A;;GA;;;{user})", 1, ctypes.byref(descriptor), None):
            raise ctypes.WinError(ctypes.get_last_error())
        attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor.value, False)
        return _PipeSecurity(attributes, descriptor.value)
    except (OSError, AttributeError, ValueError):
        logger.debug("The pipe gets Windows' default security", exc_info=True)
        return None


def _this_users_sid() -> str:
    """This program's user as Windows' text for a security id, S-1-5-21-..."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    return _account_of(kernel32.GetCurrentProcess())


def _runs_as_this_account(process_number: int) -> bool:
    """Windows: whether program ``process_number`` runs as this program's account; False when Windows won't say."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    open_process = kernel32.OpenProcess
    open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    open_process.restype = wintypes.HANDLE
    close = kernel32.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    query_limited_information = 0x1000
    process = open_process(query_limited_information, False, process_number)
    if not process:
        return False
    try:
        return _account_of(process) == _this_users_sid()
    except OSError:
        return False
    finally:
        close(process)


def _account_of(process) -> str:
    """The account the program with the handle ``process`` runs as, as Windows' text for a security id."""
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    open_token = advapi32.OpenProcessToken
    open_token.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    open_token.restype = wintypes.BOOL
    token_information = advapi32.GetTokenInformation
    token_information.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    token_information.restype = wintypes.BOOL
    to_text = advapi32.ConvertSidToStringSidW
    to_text.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    to_text.restype = wintypes.BOOL
    query_access = 0x0008
    token_user = 1
    token = wintypes.HANDLE()
    if not open_token(process, query_access, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        needed = wintypes.DWORD()
        token_information(token, token_user, None, 0, ctypes.byref(needed))
        buffer = ctypes.create_string_buffer(needed.value)
        if not token_information(token, token_user, buffer, needed, ctypes.byref(needed)):
            raise ctypes.WinError(ctypes.get_last_error())
        # TOKEN_USER begins with the user's SID_AND_ATTRIBUTES, which begins with the pointer to the SID.
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        text = wintypes.LPWSTR()
        if not to_text(sid, ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return text.value
        finally:
            kernel32.LocalFree(text)
    finally:
        kernel32.CloseHandle(token)


def _wait_for_a_launch_on(handle, released: threading.Event) -> bool:
    """Wait until a launch connects to this copy of the pipe (True) or the hold is let go (False)."""
    import _winapi

    try:
        overlapped = _winapi.ConnectNamedPipe(handle, overlapped=True)
    except OSError as trouble:
        # A launch connected and went again before the wait began: it counts as connected, and answering it finds it gone.
        if trouble.winerror == _winapi.ERROR_NO_DATA:
            return True
        raise
    wait_ms = int(LISTENER_STOP_CHECK_S * 1000)
    while not released.is_set():
        if _winapi.WaitForSingleObject(overlapped.event, wait_ms) == _winapi.WAIT_OBJECT_0:
            overlapped.GetOverlappedResult(True)
            return True
    overlapped.cancel()
    try:
        overlapped.GetOverlappedResult(True)
    except OSError:
        pass
    return False


def _close_handle(handle) -> None:
    """Close one copy of the pipe; the name is let go once every copy is closed."""
    import _winapi

    try:
        _winapi.CloseHandle(handle)
    except OSError:
        pass


def connect_to_pipe(name: str, give_up_at: float):
    """Windows: connect to the pipe ``name``, waiting up to :data:`CONNECT_WAIT_S` for a free copy of it, and no later than ``give_up_at``. multiprocessing's own Client waits 20 seconds a time."""
    import _winapi
    from multiprocessing.connection import PipeConnection

    wait_s = max(0.0, min(CONNECT_WAIT_S, give_up_at - time.monotonic()))
    _winapi.WaitNamedPipe(name, max(1, int(wait_s * 1000)))
    handle = _winapi.CreateFile(
        name,
        _winapi.GENERIC_READ | _winapi.GENERIC_WRITE,
        0,
        _winapi.NULL,
        _winapi.OPEN_EXISTING,
        # The program at the other end may learn who this is, but never act as this program: nothing here needs it to.
        _winapi.FILE_FLAG_OVERLAPPED | _SECURITY_SQOS_PRESENT | _SECURITY_IDENTIFICATION,
        _winapi.NULL,
    )
    try:
        _winapi.SetNamedPipeHandleState(handle, _winapi.PIPE_READMODE_MESSAGE, None, None)
    except BaseException:
        _winapi.CloseHandle(handle)
        raise
    return PipeConnection(handle)


def pipe_server_process(handle: int) -> Optional[int]:
    """Windows: the process number of the program at the other end of the pipe, as Windows has it; None if it can't say."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    server_process = kernel32.GetNamedPipeServerProcessId
    server_process.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
    server_process.restype = wintypes.BOOL
    number = wintypes.ULONG()
    if not server_process(handle, ctypes.byref(number)):
        return None
    if not 0 < number.value < _NO_SUCH_PROCESS:
        return None
    return number.value


def private_folder() -> Path:
    """Linux and macOS: a folder only this user can open, for the socket: the session's runtime folder when there is one, else one of Ficary's own in the temporary folder."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and _is_private(Path(runtime)):
        return Path(runtime)
    folder = Path(tempfile.gettempdir()) / f"ficary-{os.getuid()}"
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        pass
    if not _is_private(folder):
        raise PermissionError(f"{folder} can be opened by other users, or isn't a folder")
    return folder


def _is_private(folder: Path) -> bool:
    """Whether ``folder`` is a real folder (not a link) that is this user's and no one else's."""
    try:
        details = os.lstat(folder)
    except OSError:
        return False
    if not stat.S_ISDIR(details.st_mode):
        return False
    if details.st_uid != os.getuid():
        return False
    return details.st_mode & 0o077 == 0


def socket_path_for(key: str) -> Path:
    """Linux and macOS: where the copy holding the hold named ``key`` listens."""
    socket_path = private_folder() / f"ficary-{key}.sock"
    if len(os.fsencode(socket_path)) > _LONGEST_SOCKET_PATH:
        raise OSError(f"{socket_path} is too long a path for a socket")
    return socket_path


def _take_lock(place: _Place) -> Optional[Guard]:
    """Linux and macOS: lock the settings folder's lock file, listen on a socket, and write where into the lock file; None when another copy has the lock."""
    import fcntl
    import socket

    # Never through a link: the lock file is emptied and written, and a link could point it at another file.
    descriptor = os.open(place.lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        _check_lock_file(descriptor)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return None
    except BaseException:
        os.close(descriptor)
        raise
    listening = None
    try:
        socket_path = socket_path_for(place.key)
        # A socket left by a copy that ended without tidying up. Only the holder of the lock removes or makes one.
        try:
            socket_path.unlink()
        except FileNotFoundError:
            pass
        listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listening.bind(os.fspath(socket_path))
        os.chmod(socket_path, 0o600)
        listening.listen(8)
        # Where to find the socket, for launches whose environment would look elsewhere.
        note = _encode({"socket": os.fsdecode(socket_path)})
        os.ftruncate(descriptor, 0)
        os.pwrite(descriptor, note, 0)
    except BaseException:
        if listening is not None:
            listening.close()
        os.close(descriptor)
        raise
    guard = Guard(lock_descriptor=descriptor, listening_socket=listening, socket_path=socket_path)
    guard._start_listening()
    return guard


def _check_lock_file(descriptor: int) -> None:
    """Linux and macOS: refuse a lock file that isn't of Ficary's making: anything but a regular file of this user's that no one else can open and that has no other name. It is emptied and written, and a second name would have that done to another file."""
    details = os.fstat(descriptor)
    if not stat.S_ISREG(details.st_mode) or details.st_uid != os.getuid() or details.st_nlink != 1 or details.st_mode & 0o077:
        raise PermissionError("the lock file isn't one of Ficary's own making")


def _socket_of_the_holder(place: _Place) -> Optional[str]:
    """Linux and macOS: where the copy holding the lock listens, as it wrote in the lock file; None if it hasn't written it yet."""
    try:
        descriptor = os.open(place.lock_path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        _check_lock_file(descriptor)
        data = os.pread(descriptor, MAX_MESSAGE_BYTES + 1, 0)
    except OSError:
        return None
    finally:
        os.close(descriptor)
    if not data or len(data) > MAX_MESSAGE_BYTES:
        return None
    try:
        note = _decode(data)
    except ValueError:
        return None
    socket_path = note.get("socket")
    if isinstance(socket_path, str) and socket_path:
        return socket_path
    return None


def _connect(place: _Place, give_up_at: float):
    """Connect to the copy holding the hold at ``place``: the conversation, and on Windows that program's number as Windows has it (None elsewhere)."""
    if sys.platform == "win32":
        connection = connect_to_pipe(place.pipe_name, give_up_at)
        channel = _PipeChannel(connection)
        return channel, pipe_server_process(channel.handle())
    import socket

    socket_path = _socket_of_the_holder(place)
    if socket_path is None:
        raise FileNotFoundError("the copy holding the folder hasn't said where it listens yet")
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        client.settimeout(max(0.01, min(CONNECT_WAIT_S, give_up_at - time.monotonic())))
        client.connect(socket_path)
    except BaseException:
        client.close()
        raise
    return _SocketChannel(client), None


def _ask_to_come_up(place: _Place, give_up_at: float) -> Optional[str]:
    """Ask the copy holding the hold at ``place`` to bring its window up, waiting no later than ``give_up_at``; returns its answer, BUSY when it never answered, or None when it couldn't be reached or what it said wasn't a message."""
    try:
        channel, holder = _connect(place, give_up_at)
    except (OSError, EOFError, ValueError):
        logger.debug("The open copy of Ficary couldn't be reached", exc_info=True)
        return None
    if holder is not None and not _runs_as_this_account(holder):
        # Another account made the pipe first. Raised on to claim, which opens Ficary anyway: being kept closed by someone else's program mustn't happen.
        channel.close()
        raise PermissionError("the pipe Ficary finds its open window by is another account's")
    try:
        with channel:
            hello = channel.receive(give_up_at)
            if hello is None or "ficary" not in hello:
                return None
            if holder is not None:
                let_it_take_the_front(holder)
            channel.send({"ask": "show"}, give_up_at)
            reply = channel.receive(give_up_at)
    except (OSError, EOFError, ValueError):
        logger.debug("The open copy of Ficary went before it answered, or didn't answer as Ficary does", exc_info=True)
        return None
    if reply is None:
        return BUSY
    answer = reply.get("answer")
    if answer == KEPT_BACK:
        # The window is up but Windows kept it back; this launch was just started by the user, so Windows may let it put the window in front.
        if holder is not None and bring_its_window_to_the_front(holder, give_up_at):
            return SHOWN
        return BUSY
    if answer in ANSWERS:
        return answer
    return None


def let_it_take_the_front(process_number: int) -> None:
    """Let the program ``process_number`` put its window in front. Windows lets only the program the user just started do that, so the launch passes it on, as Chromium does; elsewhere nothing is needed."""
    if sys.platform != "win32" or not 0 < process_number < _NO_SUCH_PROCESS:
        return
    try:
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        allow = user32.AllowSetForegroundWindow
        allow.argtypes = [ctypes.c_ulong]
        allow.restype = ctypes.c_int
        if not allow(process_number):
            logger.debug("Windows didn't pass on leave to take the front (error %s)", ctypes.get_last_error())
    except (OSError, AttributeError):
        logger.debug("AllowSetForegroundWindow failed", exc_info=True)


def bring_its_window_to_the_front(process_number: int, give_up_at: Optional[float] = None) -> bool:
    """Windows: put the window of program ``process_number`` last in front, in front, from this program, and wait for it to get there, up to :data:`FRONT_WAIT_S` and no later than ``give_up_at``. Returns whether it did."""
    user32 = _user32()
    window = _window_last_in_front(user32, process_number)
    if window is None:
        return False
    user32.SetForegroundWindow(window)
    stop_at = time.monotonic() + FRONT_WAIT_S
    if give_up_at is not None:
        stop_at = min(stop_at, give_up_at)
    # Checked straight away, the front is often still the old window: the other program hasn't read its messages yet.
    while user32.GetForegroundWindow() != window:
        if time.monotonic() >= stop_at:
            return False
        time.sleep(FRONT_CHECK_EVERY_S)
    return True


def _encode(message: dict) -> bytes:
    return json.dumps(message).encode("utf-8")


def _decode(data: bytes) -> dict:
    """The message in ``data``; ValueError for anything that isn't one, nesting too deep to read included."""
    try:
        message = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as trouble:
        raise ValueError("not a message") from trouble
    if not isinstance(message, dict):
        raise ValueError("a message that isn't an object")
    return message


def why_no_window_opened(answer: Optional[str]) -> str:
    """What to tell the user when a launch ends without a window, after the open copy answered ``answer``."""
    from .translation import _

    if answer == CLOSING:
        return _("Ficary is still closing from the last time it was open. Try again in a moment.")
    if sys.platform == "win32":
        return _("Ficary is already open, but its window didn't come to the front. Find it with Alt+Tab, or if it isn't responding, end it in the Task Manager and start Ficary again.")
    return _("Ficary is already open, but its window didn't come to the front. Find it in your list of open windows, or if it isn't responding, quit it and start Ficary again.")


def tell_user_why_no_window_opened(answer: Optional[str]) -> None:
    """Say in a message box, in the language chosen in Preferences, why this launch opened no window."""
    try:
        import wx
    except ImportError:
        logger.warning(why_no_window_opened(answer))
        return
    app = wx.GetApp() or wx.App(False)
    _use_the_chosen_language()
    text = why_no_window_opened(answer)
    logger.warning(text)
    wx.MessageBox(text, "Ficary", wx.OK | wx.ICON_INFORMATION)
    del app


def _use_the_chosen_language() -> None:
    """Use the language chosen in Preferences, as the window would; English if it can't be read."""
    try:
        from .prefs import KEY_INTERFACE_LANGUAGE, Prefs
        from .translation import use_language

        use_language(Prefs().get(KEY_INTERFACE_LANGUAGE) or "")
    except Exception:
        logger.debug("The chosen language couldn't be read", exc_info=True)


def bring_to_front(frame) -> str:
    """Bring Ficary to the front for another launch of Ficary, on the window's thread: the window of Ficary's last in front, such as Add Story or a dialog, or else the main window, restored if it was minimized.

    Returns :data:`SHOWN`; :data:`CLOSING` once the main window is going; :data:`KEPT_BACK` when Windows kept it from the front, which the launch can then try itself.
    """
    import wx

    try:
        going = not frame or frame.IsBeingDeleted()
    except RuntimeError:
        going = True
    if going:
        return CLOSING
    if sys.platform == "win32":
        if not _front_on_windows(frame):
            logger.info("Ficary was started again while it was open, and Windows kept its window from the front.")
            return KEPT_BACK
    else:
        _restore(frame)
        frame.Raise()
        for window in wx.GetTopLevelWindows():
            if isinstance(window, wx.Dialog) and window.IsShown() and window.IsModal():
                window.Raise()
    logger.info("Ficary was started again while it was open, so its window came to the front instead of a second copy opening.")
    return SHOWN


def _restore(frame) -> None:
    """Show the main window if it was minimized or hidden."""
    if frame.IsIconized():
        frame.Iconize(False)
    if not frame.IsShown():
        frame.Show()


# Windows' numbers for the window calls below.
_GW_HWNDNEXT = 2
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
# More windows than a desktop ever has: the walk down the stacking order stops there, whatever happens.
_LONGEST_WINDOW_WALK = 10_000


def _front_on_windows(frame) -> bool:
    """Put the window of Ficary's last in front in front, or the main window if none is up. Returns whether Windows let it."""
    user32 = _user32()
    target = _window_last_in_front(user32, os.getpid())
    if target is None:
        _restore(frame)
        # Restoring the main window shows again what was hidden with it, such as a dialog in front of it after Windows+D, and that is where the keys go: the main window is switched off under it.
        target = _window_last_in_front(user32, os.getpid()) or frame.GetHandle()
    user32.SetForegroundWindow(target)
    # What is in front afterwards says whether it worked, whatever the call returned. Kept back, Windows only flashes the taskbar button.
    return user32.GetForegroundWindow() == target


def _window_last_in_front(user32, process_number: int) -> Optional[int]:
    """Program ``process_number``'s window highest in Windows' stacking order that someone could be using: shown, not minimized, not switched off, and not a tool window such as a tooltip; None when there is none.

    Windows keeps a program's windows in the order they were last in front, so this is the window the user was in: Add Story as well as a dialog in front of the main window. GetLastActivePopup would miss Add Story, which wx doesn't make the main window's own on Windows (nor the reader, a window of its own until it became a tab on 2026-12-05).
    """
    import ctypes
    from ctypes import wintypes

    window = user32.GetTopWindow(None)
    for _step in range(_LONGEST_WINDOW_WALK):
        if not window:
            return None
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == process_number and _could_be_in_use(user32, window):
            return window
        window = user32.GetWindow(window, _GW_HWNDNEXT)
    return None


def _could_be_in_use(user32, window: int) -> bool:
    """Whether ``window`` is shown, not minimized, not switched off and not a tool window."""
    if not user32.IsWindowVisible(window):
        return False
    if not user32.IsWindowEnabled(window):
        return False
    if user32.IsIconic(window):
        return False
    return not user32.GetWindowLongPtrW(window, _GWL_EXSTYLE) & _WS_EX_TOOLWINDOW


def _user32():
    """Windows' window calls, with their argument types set, so a 64-bit window number isn't cut short."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    window_calls = {
        "GetTopWindow": ([wintypes.HWND], wintypes.HWND),
        "GetWindow": ([wintypes.HWND, wintypes.UINT], wintypes.HWND),
        "GetWindowThreadProcessId": ([wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
        "IsWindowVisible": ([wintypes.HWND], wintypes.BOOL),
        "IsWindowEnabled": ([wintypes.HWND], wintypes.BOOL),
        "IsIconic": ([wintypes.HWND], wintypes.BOOL),
        "GetWindowLongPtrW": ([wintypes.HWND, ctypes.c_int], ctypes.c_ssize_t),
        "SetForegroundWindow": ([wintypes.HWND], wintypes.BOOL),
        "GetForegroundWindow": ([], wintypes.HWND),
    }
    for name, (argument_types, result_type) in window_calls.items():
        call = getattr(user32, name)
        call.argtypes = argument_types
        call.restype = result_type
    return user32
