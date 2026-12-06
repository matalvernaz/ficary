"""A stand-in Ficary for the second-launch tests on Windows: it holds a settings folder with the real guard, shows a window that the real bring_to_front brings up, and prints what happens, a line at a time, for the test to read.

Usage: second_launch_window.py SETTINGS_FOLDER TEST_PROCESS_NUMBER [--minimize] [--own-window] [--dialog] [--refuse-front] [--no-grant]

As the copy that holds the folder: --minimize minimizes the window once it has shown; --own-window opens a second window of its own, as Add Story is, and leaves that one last in front; --dialog opens a dialog in front of the window and waits in it, as Preferences does, and with --minimize minimizes the window under it, which hides the dialog too, as Windows+D does; --refuse-front makes its own attempt to take the front do nothing, as when Windows keeps a program back. Once its windows are up it lets the test's own program take the front back, which only the program in front may allow.

As a later launch: --no-grant leaves out passing on leave to take the front, so Windows keeps the open copy back unless something else lets it in front.
"""
import ctypes
import os
import sys
from pathlib import Path

import wx

from ficary import single_instance

# How long the stand-in stays open if the test never ends it.
LONGEST_RUN_MS = 90_000
# How long its windows get to show before it minimizes and hands back the front.
SETTLE_MS = 700


class KeptBack:
    """Windows' window calls, except that putting a window in front does nothing, as when Windows keeps a program back."""

    def __init__(self, user32):
        self._user32 = user32

    def __getattr__(self, name):
        return getattr(self._user32, name)

    @staticmethod
    def SetForegroundWindow(window):
        return 0


def main() -> None:
    settings_folder = Path(sys.argv[1])
    test_process_number = int(sys.argv[2])
    minimize = "--minimize" in sys.argv
    with_own_window = "--own-window" in sys.argv
    with_dialog = "--dialog" in sys.argv
    if "--refuse-front" in sys.argv:
        windows_own = single_instance._user32
        single_instance._user32 = lambda: KeptBack(windows_own())
    if "--no-grant" in sys.argv:
        single_instance.let_it_take_the_front = lambda process_number: None
    guard = single_instance.claim(settings_folder, tell_user=lambda answer: print(f"told {answer}", flush=True))
    if guard is None:
        print("handed over", flush=True)
        return
    app = wx.App(False)
    frame = wx.Frame(None, title="Second launch stand-in")
    frame.Show()
    own_window = None
    if with_own_window:
        own_window = wx.Frame(frame, title="Add Story stand-in")
        own_window.Show()
        own_window.Raise()
    dialog = wx.Dialog(frame, title="Dialog stand-in") if with_dialog else None

    def bring_up() -> str:
        answer = single_instance.bring_to_front(frame)
        print(f"brought up {answer}", flush=True)
        return answer

    def when_shown() -> None:
        if dialog is None:
            ready()
            return
        # The rest happens inside the dialog's own wait, as a launch would find it.
        wx.CallAfter(wx.CallLater, SETTLE_MS, ready)
        dialog.ShowModal()

    def ready() -> None:
        if minimize:
            frame.Iconize(True)
        ctypes.WinDLL("user32").AllowSetForegroundWindow(test_process_number)
        guard.start_answering(bring_up, wx.CallAfter)
        own_window_number = own_window.GetHandle() if own_window is not None else 0
        dialog_window = dialog.GetHandle() if dialog is not None else 0
        print(f"holding {os.getpid()} {frame.GetHandle()} {own_window_number} {dialog_window}", flush=True)

    def close() -> None:
        if dialog is not None and dialog.IsModal():
            dialog.EndModal(wx.ID_CANCEL)
        frame.Close()

    wx.CallLater(SETTLE_MS, when_shown)
    wx.CallLater(LONGEST_RUN_MS, close)
    app.MainLoop()
    guard.release()


if __name__ == "__main__":
    main()
