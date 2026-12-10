"""Opens every Ficary window and dialog with a made-up library, at its normal size, and saves a screenshot of each, plus the list of its controls in Tab order. For looking at what a sighted helper sees, on Windows (run by the Visual walk workflow) as well as on Linux, and for checking that a layout change leaves what a screen reader hears alone.

Usage: python tools/visual_walk.py <output folder>

With FICARY_WALK_TEXT_SCALE=1.5 on Windows, the system's text is made that much larger while the walk runs, as Windows' "Make text bigger" setting does, and put back when it ends. Ficary isn't DPI-aware, so Windows display scaling stretches its windows as laid out at 100%; larger text is what changes their layout. On Linux, GDK_DPI_SCALE=1.5 does the same.

No network: every connection attempt fails at once, so nothing is fetched and nothing waits. Settings and the library index go under the output folder, never into the real ones.
"""

import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

REPOSITORY = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY))


def _no_network(*args, **kwargs):
    raise OSError("no network during the visual walk")


# Block the network before anything Ficary imports can open a connection.
socket.socket.connect = _no_network
socket.create_connection = _no_network

output = Path(sys.argv[1]).resolve()
shots = output / "shots"
controls = output / "controls"
shots.mkdir(parents=True, exist_ok=True)
controls.mkdir(parents=True, exist_ok=True)

from ficary import portable  # noqa: E402

# Settings, logs and the library index live in the output folder.
portable._cached_root = output / "data"
portable._cached_root.mkdir(parents=True, exist_ok=True)



def scale_system_text(factor):
    """Make the system's text ``factor`` times its size, as Windows' Make text bigger does, until this process ends. Returns a line for the report."""
    import atexit
    import ctypes
    from ctypes import wintypes

    class LOGFONTW(ctypes.Structure):
        _fields_ = [
            ("lfHeight", wintypes.LONG),
            ("lfWidth", wintypes.LONG),
            ("lfEscapement", wintypes.LONG),
            ("lfOrientation", wintypes.LONG),
            ("lfWeight", wintypes.LONG),
            ("lfItalic", ctypes.c_ubyte),
            ("lfUnderline", ctypes.c_ubyte),
            ("lfStrikeOut", ctypes.c_ubyte),
            ("lfCharSet", ctypes.c_ubyte),
            ("lfOutPrecision", ctypes.c_ubyte),
            ("lfClipPrecision", ctypes.c_ubyte),
            ("lfQuality", ctypes.c_ubyte),
            ("lfPitchAndFamily", ctypes.c_ubyte),
            ("lfFaceName", wintypes.WCHAR * 32),
        ]

    class NONCLIENTMETRICSW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("iBorderWidth", ctypes.c_int),
            ("iScrollWidth", ctypes.c_int),
            ("iScrollHeight", ctypes.c_int),
            ("iCaptionWidth", ctypes.c_int),
            ("iCaptionHeight", ctypes.c_int),
            ("lfCaptionFont", LOGFONTW),
            ("iSmCaptionWidth", ctypes.c_int),
            ("iSmCaptionHeight", ctypes.c_int),
            ("lfSmCaptionFont", LOGFONTW),
            ("iMenuWidth", ctypes.c_int),
            ("iMenuHeight", ctypes.c_int),
            ("lfMenuFont", LOGFONTW),
            ("lfStatusFont", LOGFONTW),
            ("lfMessageFont", LOGFONTW),
            ("iPaddedBorderWidth", ctypes.c_int),
        ]

    get_metrics = 0x0029
    set_metrics = 0x002A
    tell_every_window = 0x0002
    user32 = ctypes.windll.user32
    metrics = NONCLIENTMETRICSW()
    metrics.cbSize = ctypes.sizeof(NONCLIENTMETRICSW)
    if not user32.SystemParametersInfoW(get_metrics, metrics.cbSize, ctypes.byref(metrics), 0):
        raise ctypes.WinError()
    original = NONCLIENTMETRICSW.from_buffer_copy(metrics)
    before = metrics.lfMessageFont.lfHeight
    for font in ("lfCaptionFont", "lfSmCaptionFont", "lfMenuFont", "lfStatusFont", "lfMessageFont"):
        getattr(metrics, font).lfHeight = round(getattr(metrics, font).lfHeight * factor)
    # Title and menu bars as tall as their larger text.
    for height in ("iCaptionHeight", "iSmCaptionHeight", "iMenuHeight"):
        setattr(metrics, height, round(getattr(metrics, height) * factor))
    if not user32.SystemParametersInfoW(set_metrics, metrics.cbSize, ctypes.byref(metrics), tell_every_window):
        raise ctypes.WinError()
    atexit.register(user32.SystemParametersInfoW, set_metrics, original.cbSize, ctypes.byref(original), tell_every_window)
    # Lists and trees draw their items in the icon title font, a setting of its own.
    get_icon_font = 0x001F
    set_icon_font = 0x0022
    icon_font = LOGFONTW()
    if not user32.SystemParametersInfoW(get_icon_font, ctypes.sizeof(LOGFONTW), ctypes.byref(icon_font), 0):
        raise ctypes.WinError()
    original_icon_font = LOGFONTW.from_buffer_copy(icon_font)
    icon_before = icon_font.lfHeight
    icon_font.lfHeight = round(icon_font.lfHeight * factor)
    if not user32.SystemParametersInfoW(set_icon_font, ctypes.sizeof(LOGFONTW), ctypes.byref(icon_font), tell_every_window):
        raise ctypes.WinError()
    atexit.register(user32.SystemParametersInfoW, set_icon_font, ctypes.sizeof(LOGFONTW), ctypes.byref(original_icon_font), tell_every_window)
    return f"system text made {factor} times larger: message font height {before} -> {metrics.lfMessageFont.lfHeight}, icon title font {icon_before} -> {icon_font.lfHeight}"


# Before wx starts, which reads the system's text size once.
text_scale = float(os.environ.get("FICARY_WALK_TEXT_SCALE") or 1)
text_scale_note = None
if text_scale != 1 and sys.platform == "win32":
    text_scale_note = scale_system_text(text_scale)

import wx  # noqa: E402

from ficary import gui  # noqa: E402
from ficary import prefs as prefs_module  # noqa: E402
from ficary.exporters import export_epub  # noqa: E402
from ficary.library.scanner import scan  # noqa: E402
from ficary.models import Chapter, Story  # noqa: E402

# A made-up library of three stories, one of them finished.
library_root = output / "Fanfic"
library_root.mkdir(parents=True, exist_ok=True)
books = []
made_up_stories = [
    ("The Long Road Home", "Harry Potter", "In-Progress", 12),
    ("Lanterns at Low Tide", "Original", "Complete", 5),
    ("Stars Over the Harbour", "Star Wars", "In-Progress", 30),
]
for number, (title, fandom, status, chapter_count) in enumerate(made_up_stories, 1):
    story_id = 1000 + number
    story = Story(
        id=story_id, title=title, author="Someone Writes",
        summary="A made-up story for looking at the windows.",
        url=f"https://www.fanfiction.net/s/{story_id}/1/",
    )
    story.metadata = {"status": status, "category": fandom, "rating": "T", "genre": "Drama"}
    paragraph = "The wind came off the ridge and the riders kept low. " * 30
    story.chapters = [
        Chapter(number=chapter, title=f"Chapter {chapter} - Somewhere new", html=f"<p>Chapter {chapter} of {title}. {paragraph}</p>")
        for chapter in range(1, chapter_count + 1)
    ]
    books.append(Path(export_epub(story, str(library_root))))
scan(library_root)

# The main window asks questions and checks the library at start; neither belongs in a walk.
gui.MainFrame._library_questions_at_start = lambda self: None
gui.MainFrame._start_story_check_at_launch = lambda self: None
gui.MainFrame._get_clipboard = lambda self: ""

app = wx.App(False)
main_window = gui.MainFrame()
main_window.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(library_root))
main_window.Show()
# The moments the app's own event loop runs once the window shows, when
# what the window queued for then happens: the cursor going to the story
# list's search box. The windows are switched on meanwhile, as they are in
# the app; settle's SafeYield switches them off, and the cursor can't be
# put in a switched-off window (Windows says SetFocus failed).
opening_loop = wx.GUIEventLoop()
opening_loop_running = wx.EventLoopActivator(opening_loop)
opening_ends = time.monotonic() + 0.5
while time.monotonic() < opening_ends:
    while opening_loop.Pending():
        opening_loop.Dispatch()
    opening_loop.ProcessIdle()
    app.ProcessPendingEvents()
    time.sleep(0.03)
del opening_loop_running
report = [f"display: {wx.GetDisplaySize().width}x{wx.GetDisplaySize().height}, platform: {wx.PlatformInfo[1]}"]
if text_scale_note:
    report.append(text_scale_note)
# The size text is drawn at: proof the larger text took.
default_font = wx.SystemSettings.GetFont(wx.SYS_DEFAULT_GUI_FONT)
report.append(f"default font: {default_font.GetFaceName()} {default_font.GetFractionalPointSize()}pt, {main_window.GetTextExtent('Ficary').height}px tall")
if wx.Platform == "__WXMSW__":
    # Whether the process scales itself for the display or Windows
    # stretches it: a process Windows stretches is laid out as at 100%.
    import ctypes

    awareness = ctypes.c_int(-1)
    ctypes.windll.shcore.GetProcessDpiAwareness(None, ctypes.byref(awareness))
    meaning = {0: "unaware (Windows stretches it)", 1: "system aware", 2: "per-monitor aware"}.get(awareness.value, "unknown")
    report.append(f"process DPI awareness: {awareness.value} {meaning}; main window DPI scale {main_window.GetDPIScaleFactor()}")


def settle(seconds=0.6):
    """Let the window draw and lay itself out."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        wx.SafeYield()
        time.sleep(0.03)


def grab(window, path):
    """Save a picture of ``window``, its frame included where the platform draws one."""
    if wx.Platform == "__WXMSW__":
        # PrintWindow draws the window into a bitmap even where it runs past the edge of the screen.
        import ctypes

        size = window.GetSize()
        bitmap = wx.Bitmap(size.width, size.height)
        memory = wx.MemoryDC(bitmap)
        render_full_content = 2
        ctypes.windll.user32.PrintWindow(window.GetHandle(), memory.GetHDC(), render_full_content)
        memory.SelectObject(wx.NullBitmap)
        bitmap.SaveFile(str(path), wx.BITMAP_TYPE_PNG)
        return
    # Elsewhere ImageMagick takes it from the X display.
    subprocess.run(["import", "-window", str(window.GetHandle()), str(path)], check=False)


def describe(control):
    """One line for a control: its kind, its label and its name, as a screen reader is given them."""
    kind = type(control).__name__
    label = " ".join(control.GetLabel().split()) if hasattr(control, "GetLabel") else ""
    name = control.GetName()
    shown = "" if control.IsShown() else " (hidden)"
    enabled = "" if control.IsEnabled() else " (disabled)"
    return f"{kind}: label={label!r} name={name!r}{shown}{enabled}"


def tab_order(window, depth=0):
    """Every control under ``window``, in the order Tab reaches them: the order they were made in."""
    lines = []
    for child in window.GetChildren():
        if isinstance(child, wx.TopLevelWindow):
            continue
        lines.append("  " * depth + describe(child))
        lines.extend(tab_order(child, depth + 1))
    return lines


def snap(name, window):
    """Screenshot ``window`` and note its size."""
    window.Raise()
    settle()
    grab(window, shots / f"{name}.png")
    size = window.GetSize()
    report.append(f"{name}: {size.width}x{size.height}")


def find_notebook(window):
    """The first notebook inside ``window``, or None."""
    for child in window.GetChildren():
        if isinstance(child, wx.Notebook):
            return child
        found = find_notebook(child)
        if found is not None:
            return found
    return None


def describe_focus(window):
    """The control that has the focus, if it is in ``window``."""
    focused = wx.Window.FindFocus()
    if focused is None:
        return "nothing"
    if focused.GetTopLevelParent() is not window:
        return "elsewhere"
    return describe(focused)


def walk(name, make, *, pages=False, keep=False, then=None):
    """Open a window, screenshot it (each page of its notebook with ``pages``), list its controls, and close it unless ``keep``. ``then`` is called with the window for any extra states to capture."""
    try:
        window = make()
        from ficary import gui_layout

        # Measured on first show (notebook pages not sized yet), or as built.
        deferred = gui_layout._pages_unsized(window)
        if not window.IsShown():
            window.Show()
        settle()
        report.append(f"{name}: measured {'on first show' if deferred else 'as built'}; focus on {describe_focus(window)}")
        (controls / f"{name}.txt").write_text("\n".join(tab_order(window)) + "\n", encoding="utf-8")
        notebook = find_notebook(window) if pages else None
        if notebook is not None:
            for page in range(notebook.GetPageCount()):
                notebook.SetSelection(page)
                settle(0.3)
                page_name = notebook.GetPageText(page).replace("&", "").replace(" ", "_")
                snap(f"{name}-{page + 1}-{page_name}", window)
        else:
            snap(name, window)
        if then is not None:
            then(window)
        if not keep:
            window.Destroy()
            settle(0.2)
        return window
    except Exception:
        report.append(f"{name}: FAILED\n" + traceback.format_exc(limit=4))
        return None


def audiobook_format(window):
    """The Add Story window with Format set to audio, which shows the voice settings."""
    choice = main_window.format_ctrl
    choice.SetSelection(choice.FindString("audio"))
    main_window._update_audio_panel_visibility()
    settle()
    snap("add-story-window-audio", window)
    choice.SetSelection(choice.FindString("epub"))
    main_window._update_audio_panel_visibility()


def scrolled_areas(window):
    """Every scrolled area inside ``window``."""
    found = []
    for child in window.GetChildren():
        if isinstance(child, wx.ScrolledWindow):
            found.append(child)
        found.extend(scrolled_areas(child))
    return found


def scrolled_to_the_end(window):
    """The window with every scrolled area in it scrolled to the bottom."""
    for area in scrolled_areas(window):
        area.Scroll(0, area.GetVirtualSize().height)
    settle()
    snap(f"{window.GetTitle().lower().replace(' ', '-')}-scrolled-to-the-end", window)


def last_button_focused(window):
    """Optional Features scrolled back to the top, then the last Install button given the focus, as Tab gives it: it should come into view."""
    for area in scrolled_areas(window):
        area.Scroll(0, 0)
    settle()
    last = list(window._buttons.values())[-1]
    last.SetFocus()
    settle()
    snap("optional-features-last-button-focused", window)


def ai_settings_claude_code(window):
    """The AI settings window with Claude Code chosen: the key box is switched off and the address box is the program's location."""
    choice = window.provider_ctrl
    choice.SetSelection(window._PROVIDER_KEYS.index("claude-code"))
    event = wx.CommandEvent(wx.EVT_CHOICE.typeId, choice.GetId())
    event.SetEventObject(choice)
    choice.GetEventHandler().ProcessEvent(event)
    settle()
    (controls / "ai-settings-claude-code.txt").write_text("\n".join(tab_order(window)) + "\n", encoding="utf-8")
    snap("ai-settings-claude-code", window)


def optional_features_states(window):
    scrolled_to_the_end(window)
    last_button_focused(window)


def photograph_screen(path):
    """Save a picture of the whole screen. A popup menu is a window of its own, so a picture of the window it belongs to leaves the menu out."""
    if wx.Platform == "__WXMSW__":
        screen = wx.ScreenDC()
        size = screen.GetSize()
        bitmap = wx.Bitmap(size.width, size.height)
        memory = wx.MemoryDC(bitmap)
        memory.Blit(0, 0, size.width, size.height, screen, 0, 0)
        memory.SelectObject(wx.NullBitmap)
        bitmap.SaveFile(str(path), wx.BITMAP_TYPE_PNG)
        return
    subprocess.run(["import", "-window", "root", str(path)], check=False)


def close_open_menu():
    """Close the popup menu that is open, as Escape does."""
    if wx.Platform == "__WXMSW__":
        import ctypes

        ctypes.windll.user32.EndMenu()
        return
    wx.UIActionSimulator().Char(wx.WXK_ESCAPE)


def story_menu(window):
    """The main window with a story's own menu open, asked for as Shift+F10 asks for it on the second story. Showing a menu does not return until it closes, so a timer photographs the screen while it is up and then closes it. The menu's items are listed beside the controls."""
    panel = window.library_panel
    story_list = panel.list_ctrl
    window.Raise()
    story_list.SetFocus()
    story_list.Select(1)
    story_list.Focus(1)
    settle()
    item_lines = []
    for action in panel._story_actions(panel._visible[1]):
        if action is None:
            item_lines.append("(separator)")
        else:
            item_lines.append(f"MenuItem: label={action.label!r}" + (" (unavailable)" if action.unavailable else ""))
    (controls / "main-window-story-menu.txt").write_text("\n".join(item_lines) + "\n", encoding="utf-8")
    photographed = []

    def photograph_then_close():
        photograph_screen(shots / "main-window-story-menu.png")
        photographed.append(True)
        close_open_menu()

    def give_up():
        # The menu is still open, so the walk would wait on it for ever. Say so and stop.
        report.append("main-window-story-menu: FAILED, the menu did not close")
        (output / "sizes.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
        print("\n".join(report), flush=True)
        os._exit(3)

    wx.CallLater(900, photograph_then_close)
    stuck = wx.CallLater(20000, give_up)
    request = wx.ContextMenuEvent(wx.wxEVT_CONTEXT_MENU, story_list.GetId(), wx.DefaultPosition)
    request.SetEventObject(story_list)
    story_list.GetEventHandler().ProcessEvent(request)
    stuck.Stop()
    if photographed:
        report.append("main-window-story-menu: photographed with the menu open, then closed")
    else:
        report.append("main-window-story-menu: NOT photographed, the menu never opened or closed before the picture")


def end_the_walk_if_stuck(seconds, what):
    """A timer, already started, that ends the whole walk and says what was under way unless it is cancelled within ``seconds``. Windows' own list control waits inside Windows for a mouse button to come back up, where a timer of wx's cannot reach it, so this one runs on a thread of its own."""

    def give_up():
        report.append(f"{what}: FAILED, still waiting after {seconds} seconds")
        (output / "sizes.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
        print("\n".join(report), flush=True)
        os._exit(3)

    timer = threading.Timer(seconds, give_up)
    timer.daemon = True
    timer.start()
    return timer


def wait_for_input(seconds):
    """Let the windows take key presses, mouse clicks and posted messages for a while, by running an event loop for that long. ``settle`` cannot be used for this: wx.SafeYield switches every window off while it runs, so input sent meanwhile is thrown away. A plain yield cannot either: on Windows it hands a queued message out through the event loop that is running, and a walk has none (wxGUIEventLoop::DoYieldFor stops as soon as wxApp::Dispatch answers false, which it does with no loop running), so every key press and click stayed in the queue unread."""
    loop = wx.GUIEventLoop()
    running = wx.EventLoopActivator(loop)
    try:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            while loop.Pending() and time.monotonic() < end:
                loop.Dispatch()
            loop.ProcessIdle()
            # What other threads asked the window to do (wx.CallAfter). On GTK neither of the above hands those out in a loop of this kind, so a rescan's "finished" never reached the window.
            wx.GetApp().ProcessPendingEvents()
            time.sleep(0.03)
    finally:
        del running


def close_a_menu_bar_left_open(noted):
    """On Windows, F10 coming back up opens the menu bar unless a menu was shown in the meantime, as a real one is and a stand-in is not. The menu bar then waits inside Windows for a key, and the walk with it. If the menu bar is open, close it and add to ``noted``."""
    if wx.Platform != "__WXMSW__":
        return
    import ctypes
    from ctypes import wintypes

    class ThreadWindows(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("hwndActive", wintypes.HWND),
            ("hwndFocus", wintypes.HWND),
            ("hwndCapture", wintypes.HWND),
            ("hwndMenuOwner", wintypes.HWND),
            ("hwndMoveSize", wintypes.HWND),
            ("hwndCaret", wintypes.HWND),
            ("rcCaret", wintypes.RECT),
        ]

    in_menu_mode = 0x00000004
    windows = ThreadWindows()
    windows.cbSize = ctypes.sizeof(windows)
    this_thread = ctypes.windll.kernel32.GetCurrentThreadId()
    if ctypes.windll.user32.GetGUIThreadInfo(this_thread, ctypes.byref(windows)) and windows.flags & in_menu_mode:
        noted.append(True)
        ctypes.windll.user32.EndMenu()


def press_keys(simulator, key_code, modifiers, xdotool_name):
    """Press a key as a person would. Off Windows, xdotool does it where it is installed: wx's own simulator cannot send the Applications key there."""
    import shutil

    if wx.Platform != "__WXMSW__" and shutil.which("xdotool"):
        subprocess.run(["xdotool", "key", xdotool_name], check=False)
        return
    simulator.Char(key_code, modifiers)


def story_menu_by_real_input(window):
    """Whether real key presses and mouse clicks reach the story list's handlers: a right click on a story, one on the blank space under the stories (which should ask for nothing), Shift+F10, the Applications key, the Delete key, and Story Actions by Alt+N and by a click. No menu is shown and nothing is deleted; stand-ins note each request. The report also says where the focus was, since keys go to whatever has it."""
    panel = window.library_panel
    story_list = panel.list_ctrl
    asked = []
    deletions = []

    def note_the_request(menu, position):
        asked.append(position)
        return wx.ID_NONE

    shown_for = []
    show_the_menu = panel._show_story_menu

    def note_the_story_then_show(row, position):
        shown_for.append(row.title)
        return show_the_menu(row, position)

    panel._ask_menu = note_the_request
    panel._show_story_menu = note_the_story_then_show
    panel._delete_story = lambda row: deletions.append(row.title)
    stuck = end_the_walk_if_stuck(240, "real input")
    try:
        window.Raise()
        story_list.SetFocus()
        story_list.Select(0)
        story_list.Focus(0)
        settle()
        wait_for_input(0.5)
        simulator = wx.UIActionSimulator()

        def tried(name, action):
            menus_before = len(asked)
            stories_before = len(shown_for)
            deletions_before = len(deletions)
            menu_bar_opened = []
            closer = wx.CallLater(700, close_a_menu_bar_left_open, menu_bar_opened)
            action()
            wait_for_input(1.0)
            closer.Stop()
            requests = asked[menus_before:]
            if not requests:
                outcome = "no menu asked for"
            else:
                where = "at the mouse" if requests[0] is None else f"at ({requests[0].x}, {requests[0].y}) in the list"
                outcome = f"{len(requests)} menu asked for, for {shown_for[stories_before:]}, {where}"
            if deletions[deletions_before:]:
                outcome += f"; asked to delete {deletions[deletions_before:]}"
            if menu_bar_opened:
                outcome += "; the menu bar then opened, as it does when F10 comes up and no menu was shown, and was closed"
            report.append(f"real input, {name}: {outcome}; selected row {story_list.GetFirstSelected()}, focused row {story_list.GetFocusedItem()}; focus on {describe_focus(window)}")

        def click_at(point, button):
            simulator.MouseMove(point.x, point.y)
            simulator.MouseClick(button)

        # The mouse first: a click in the window is also what makes it the one the keyboard goes to.
        third = story_list.GetItemRect(2)
        on_the_third_story = story_list.ClientToScreen(wx.Point(third.x + 40, third.y + third.height // 2))
        tried("right click on the third story", lambda: click_at(on_the_third_story, wx.MOUSE_BTN_RIGHT))
        last = story_list.GetItemRect(story_list.GetItemCount() - 1)
        blank_height = story_list.GetClientSize().height - (last.y + last.height)
        if blank_height >= 8:
            # Half way down whatever blank space there is: a fixed distance ran off the end of a short list.
            under_the_stories = story_list.ClientToScreen(wx.Point(last.x + 40, last.y + last.height + blank_height // 2))
            tried("right click on blank space under the stories", lambda: click_at(under_the_stories, wx.MOUSE_BTN_RIGHT))
        else:
            report.append("real input, right click on blank space under the stories: not tried, the list has none")
        second = story_list.GetItemRect(1)
        on_the_second_story = story_list.ClientToScreen(wx.Point(second.x + 40, second.y + second.height // 2))
        tried("left click on the second story", lambda: click_at(on_the_second_story, wx.MOUSE_BTN_LEFT))
        report.append(f"real input: the second story's row ends at y={second.y + second.height} in the list, which a menu asked for from the keyboard opens under")
        tried("Shift+F10 on the second story", lambda: press_keys(simulator, wx.WXK_F10, wx.MOD_SHIFT, "shift+F10"))
        tried("Applications key on the second story", lambda: press_keys(simulator, wx.WXK_WINDOWS_MENU, wx.MOD_NONE, "Menu"))
        tried("Delete key on the second story", lambda: press_keys(simulator, wx.WXK_DELETE, wx.MOD_NONE, "Delete"))
        tried("Alt+N, the Story Actions button's key", lambda: press_keys(simulator, ord("N"), wx.MOD_ALT, "alt+n"))
        button = panel.actions_btn.GetScreenRect()
        on_the_button = wx.Point(button.x + button.width // 2, button.y + button.height // 2)
        tried("left click on the Story Actions button", lambda: click_at(on_the_button, wx.MOUSE_BTN_LEFT))

        # Delete with another key held is another key.
        tried("left click on the second story, to put the keyboard back in the list", lambda: click_at(on_the_second_story, wx.MOUSE_BTN_LEFT))
        tried("Shift+Delete on the second story", lambda: press_keys(simulator, wx.WXK_DELETE, wx.MOD_SHIFT, "shift+Delete"))
        tried("Ctrl+Delete on the second story", lambda: press_keys(simulator, wx.WXK_DELETE, wx.MOD_CONTROL, "ctrl+Delete"))
        tried("Alt+Delete on the second story", lambda: press_keys(simulator, wx.WXK_DELETE, wx.MOD_ALT, "alt+Delete"))
        # Keys that pass through the Delete handler on their way to the list, and must get there.
        tried("Down arrow on the second story", lambda: press_keys(simulator, wx.WXK_DOWN, wx.MOD_NONE, "Down"))
        tried("the letter L, by which a list jumps to a title", lambda: press_keys(simulator, ord("L"), wx.MOD_NONE, "l"))

        # The focus on one story and the selection on another: which does each way in act on?
        def focus_below_the_selection():
            click_at(on_the_second_story, wx.MOUSE_BTN_LEFT)
            wait_for_input(0.4)
            press_keys(simulator, wx.WXK_DOWN, wx.MOD_CONTROL, "ctrl+Down")
            wait_for_input(0.4)
            return f"selected row {story_list.GetFirstSelected()}, focused row {story_list.GetFocusedItem()}"

        for name, key_code, modifiers, xdotool_name in (
            ("Shift+F10", wx.WXK_F10, wx.MOD_SHIFT, "shift+F10"),
            ("Alt+N", ord("N"), wx.MOD_ALT, "alt+n"),
            ("Delete", wx.WXK_DELETE, wx.MOD_NONE, "Delete"),
        ):
            state = focus_below_the_selection()
            tried(f"{name} after Ctrl+Down from the second story ({state})", lambda: press_keys(simulator, key_code, modifiers, xdotool_name))

        # No story selected at all, which a click on blank space does on Windows.
        if blank_height >= 8:
            for name, key_code, modifiers, xdotool_name in (
                ("Alt+N", ord("N"), wx.MOD_ALT, "alt+n"),
                ("Shift+F10", wx.WXK_F10, wx.MOD_SHIFT, "shift+F10"),
                ("Delete", wx.WXK_DELETE, wx.MOD_NONE, "Delete"),
            ):
                click_at(on_the_second_story, wx.MOUSE_BTN_LEFT)
                wait_for_input(0.4)
                click_at(under_the_stories, wx.MOUSE_BTN_LEFT)
                wait_for_input(0.4)
                state = f"selected row {story_list.GetFirstSelected()}, focused row {story_list.GetFocusedItem()}"
                tried(f"{name} after a click on blank space ({state})", lambda: press_keys(simulator, key_code, modifiers, xdotool_name))
    finally:
        stuck.cancel()
        del panel._ask_menu
        del panel._show_story_menu
        del panel._delete_story


def real_menu_by_real_keys(window):
    """A story's own menu opened for real by a real key press, with nothing stood in: Shift+F10, then the Applications key. Each time the menu is closed again as Escape closes it. On Windows this also says whether the menu bar is left open afterwards, which F10 coming back up does when no menu is showing by then."""
    panel = window.library_panel
    story_list = panel.list_ctrl
    show_the_real_menu = panel._ask_menu
    opened = []

    stayed_open = []

    def note_then_show(menu, position):
        opened.append(sum(1 for item in menu.GetMenuItems() if not item.IsSeparator()))
        # Showing a menu does not return until it closes. One that never appeared returns at once, so how long this took says whether it was really up.
        started = time.monotonic()
        chosen = show_the_real_menu(menu, position)
        stayed_open.append(time.monotonic() - started)
        return chosen

    panel._ask_menu = note_then_show
    stuck = end_the_walk_if_stuck(120, "real keys, real menu")
    try:
        window.Raise()
        story_list.SetFocus()
        story_list.Select(1)
        story_list.Focus(1)
        wait_for_input(0.5)
        simulator = wx.UIActionSimulator()
        for name, key_code, modifiers, xdotool_name in (
            ("Shift+F10", wx.WXK_F10, wx.MOD_SHIFT, "shift+F10"),
            ("Applications key", wx.WXK_WINDOWS_MENU, wx.MOD_NONE, "Menu"),
        ):
            before = len(opened)
            menu_bar_opened = []
            # The menu first, then a look at the menu bar once the menu is gone.
            close_the_menu = wx.CallLater(1200, close_open_menu)
            close_the_menu_bar = wx.CallLater(2200, close_a_menu_bar_left_open, menu_bar_opened)
            press_keys(simulator, key_code, modifiers, xdotool_name)
            wait_for_input(3.0)
            close_the_menu.Stop()
            close_the_menu_bar.Stop()
            times = len(opened) - before
            if times == 0:
                outcome = "the menu was NOT asked for"
            elif times > 1:
                outcome = f"the menu was asked for {times} times"
            elif stayed_open[before] < 0.5:
                outcome = f"the menu was asked for but did NOT stay open ({stayed_open[before]:.2f} s)"
            else:
                outcome = f"the menu, with {opened[before]} commands, was open for {stayed_open[before]:.1f} s until it was closed"
            if wx.Platform == "__WXMSW__":
                outcome += "; the menu bar WAS left open afterwards, and was closed" if menu_bar_opened else "; the menu bar was not left open afterwards"
            report.append(f"real keys, real menu, {name} on the second story: {outcome}; cursor on row {story_list.GetFirstSelected()}; focus on {describe_focus(window)}")
    finally:
        stuck.cancel()
        del panel._ask_menu


def status_bar_during_the_note_check(window):
    """The main window while the AI note check runs on one story of a batch: the longest sentence the status bar is given, to see how much of it shows."""
    from ficary import activity

    sentence = 'Downloading 2 of 5: "Stars Over the Harbour", checking chapter 12 of 35 for author\'s notes.'
    with activity.Job(sentence):
        window.GetStatusBar().refresh()
        snap("main-window-status-bar", window)
        report.append(f"main-window-status-bar: the bar holds {window.GetStatusBar().GetStatusText()!r}")
    window.GetStatusBar().refresh()


# The main window and the Add Story window. (The Library window went on
# 2026-12-01: its settings are a page of Preferences, below, and its update
# options are the Check for Updates with Options dialog.)
walk("main-window", lambda: main_window, keep=True, then=status_bar_during_the_note_check)
try:
    story_menu(main_window)
    story_menu_by_real_input(main_window)
    real_menu_by_real_keys(main_window)
except Exception:
    report.append("main-window-story-menu: FAILED\n" + traceback.format_exc(limit=4))
walk("add-story-window", lambda: main_window.add_story_frame, keep=True, then=audiobook_format)
main_window.add_story_frame.Hide()

# The library's own windows and dialogs.
from ficary.library.browser import LibraryBrowserFrame  # noqa: E402
from ficary.library.gui import AbandonedStoriesDialog, ReorganizePreviewDialog, ReviewDialog, UpdateOptionsDialog  # noqa: E402
from ficary.library.index import LibraryIndex  # noqa: E402
from ficary.library.reorganizer import MoveOp  # noqa: E402

library_window = main_window
walk("update-options", lambda: UpdateOptionsDialog(main_window))
walk("library-browser", lambda: LibraryBrowserFrame(main_window, main_window.prefs))
walk("reorganize-preview", lambda: ReorganizePreviewDialog(library_window, root=library_root, moves=[
    MoveOp(source=books[0], target=library_root / "Harry Potter" / books[0].name, source_url="https://www.fanfiction.net/s/1001/1/"),
    MoveOp(source=books[1], target=library_root / "Original" / books[1].name, source_url="https://www.fanfiction.net/s/1002/1/"),
]))
walk("review-ambiguous", lambda: ReviewDialog(library_window, idx=LibraryIndex.load(), root=library_root, untrackable=[
    {"relpath": "Misc/Some Old Download.epub", "title": "Some Old Download", "author": "Unknown"},
    {"relpath": "Misc/Another One.html", "title": "Another One", "author": "Someone"},
]))
walk("abandoned-stories", lambda: AbandonedStoriesDialog(library_window, library_root))

# Preferences, one screenshot per page.
from ficary.preferences import PreferencesDialog  # noqa: E402

walk("preferences", lambda: PreferencesDialog(main_window, main_window.prefs, main_frame=main_window), pages=True)

# The download and audiobook dialogs.
from ficary import gui_dialogs  # noqa: E402

works = [
    {"title": "The Long Road Home", "author": "Someone Writes", "words": "36,000", "chapters": "12", "rating": "T", "status": "In-Progress", "updated": "2026-11-20", "url": "https://www.fanfiction.net/s/1001/1/", "section": "own"},
    {"title": "A Favourite of Theirs", "author": "Other Person", "words": "120,000", "chapters": "40", "rating": "M", "status": "Complete", "updated": "2025-03-02", "url": "https://www.fanfiction.net/s/1009/1/", "section": "favorites"},
]
walk("story-picker", lambda: gui_dialogs.StoryPickerDialog(main_window, "Stories by Someone Writes", works, prefs=main_window.prefs))
own_works = [dict(work, section="own") for work in works]
walk("story-picker-own-stories-only", lambda: gui_dialogs.StoryPickerDialog(main_window, "Stories by Someone Writes", own_works, prefs=main_window.prefs))
walk("multi-picker", lambda: gui_dialogs.MultiPickerDialog(main_window, "Genres", ["Adventure", "Drama", "Fantasy", "LitRPG", "Romance", "Sci-fi"], initial=["Drama"]))
walk("series-parts", lambda: gui_dialogs.SeriesPartsDialog(main_window, "A Made-up Series", [
    {"title": "Part One", "author": "Someone Writes", "words": "12,000", "rating": "T", "url": "https://example.org/1"},
    {"title": "Part Two", "author": "Someone Writes", "words": "15,500", "rating": "T", "url": "https://example.org/2"},
]))
walk("optional-features", lambda: gui_dialogs.OptionalFeaturesDialog(main_window), then=optional_features_states)
walk("tts-providers", lambda: gui_dialogs.TtsProvidersDialog(main_window, main_window.prefs))
walk("ai-settings", lambda: gui_dialogs.LlmSettingsDialog(main_window, main_window.prefs), then=ai_settings_claude_code)
walk("add-from-url-list", lambda: gui_dialogs.AddFromUrlListDialog(main_window))
voice_map = SimpleNamespace(mapping={"Harry": "en-GB-RyanNeural", "Hermione": "en-GB-SoniaNeural"}, save=lambda: None)
walk("voice-preview", lambda: gui_dialogs.VoicePreviewDialog(main_window, [
    {"name": "Harry", "gender": "male", "voice": "en-GB-RyanNeural", "count": 42},
    {"name": "Hermione", "gender": "female", "voice": "en-GB-SoniaNeural", "count": 37},
], voice_map, "en-US-AriaNeural"))
walk("update-progress", lambda: gui._UpdateProgressDialog(main_window, "v9.9.9", threading.Event()))

# The main window's Search tab, on each site in turn (the search was a
# window of its own until 2026-12-01).
def search_tab_on(site_key):
    main_window._open_search(site_key)
    return main_window


def royal_road_on_a_list(window):
    """Royal Road's form with its Browse box on a list, which switches off everything a list takes no notice of."""
    panel = main_window.search_area.panel_for("royalroad")
    browse = panel.filter_ctrls["list"]
    browse.SetSelection(browse.FindString("Trending"))
    panel._refresh_rr_controls()
    panel.Layout()
    settle()
    snap("search-royalroad-list", window)
    (controls / "search-royalroad-list.txt").write_text("\n".join(tab_order(window)) + "\n", encoding="utf-8")
    browse.SetSelection(0)
    panel._refresh_rr_controls()
    panel.Layout()


for _accelerator, site_key, _label in main_window._SEARCH_MENU_ITEMS:
    walk(
        f"search-{site_key}", lambda site_key=site_key: search_tab_on(site_key), keep=True,
        then=royal_road_on_a_list if site_key == "royalroad" else None,
    )

# The watchlist: the main window's Watchlist tab, and its two Add dialogs.
from ficary import gui_watchlist  # noqa: E402


def watchlist_tab():
    main_window._on_watchlist_menu(None)
    return main_window


walk("watchlist", watchlist_tab, keep=True)
main_window._select_tab(main_window.library_panel)
walk("add-url-watch", lambda: gui_watchlist.AddURLWatchDialog(main_window, gui_watchlist.WATCH_TYPE_STORY, channels=["Status pane", "Email"]))
walk("add-search-watch", lambda: gui_watchlist.AddSearchWatchDialog(main_window, channels=["Status pane", "Email"]))

# The Reader tab, with a story open on it, and the reader's bookmarks.
from ficary.reader.gui import _BookmarksDialog  # noqa: E402
from ficary.reader.source import StorySource  # noqa: E402

reader_source = StorySource.from_file(books[0], url="https://www.fanfiction.net/s/1001/1/", title="The Long Road Home", author="Someone Writes")


def reader_tab():
    main_window._show_reader(reader_source)
    return main_window


walk("reader", reader_tab, keep=True)
bookmarks = [
    SimpleNamespace(name="Where I stopped", chapter_number=3, excerpt="The wind came off the ridge"),
    SimpleNamespace(name="Good bit", chapter_number=7, excerpt=""),
]
walk("reader-bookmarks", lambda: _BookmarksDialog(main_window, bookmarks))

# The reader's Find, and its Find All list with a few rows (shown, it fills itself a moment later, as it does in Ficary).
from ficary.find_settings import FindSettings  # noqa: E402
from ficary.reader.find_dialog import FindAllDialog, FindDialog  # noqa: E402

found_rows = [
    "Chapter 2: The wind came off the ridge and the dragon woke.",
    "Chapter 3: Nobody had seen a dragon in the valley for a hundred years, not since the old king's time, when the river still ran past the mill and the…",
    "Chapter 7: The dragon was gone by morning.",
]
walk("reader-find", lambda: FindDialog(main_window, query="dragon", history=["dragon", "the ridge"], settings=FindSettings(), on_find_next=lambda query, settings: None, on_find_all=lambda query, settings: None))
walk("reader-find-all", lambda: FindAllDialog(main_window, count=len(found_rows), first_row=1, label_of=found_rows.__getitem__))
if main_window.reader_panel is not None:
    main_window._on_close_story()

# The soundscape editor.
from ficary.soundscape.editor import SoundscapeEditorDialog  # noqa: E402

walk("soundscape-editor", lambda: SoundscapeEditorDialog(main_window))



def folder_window_on_windows():
    """On Windows, Open Containing Folder for real, as the program does it: files with awkward names (a comma, an ampersand, a percent sign, brackets), each in turn, then Windows is asked which folder windows are open and what is selected and focused in each. Last in the walk, so a folder window cannot get in front of anything that is photographed.

    Only the folders made here are looked at and closed, each matched by its whole path: they are made inside a folder new to this run, so no window that was open already can be taken for one of them or closed with them."""
    if wx.Platform != "__WXMSW__":
        return
    import tempfile

    from ficary.library import browser

    probe_home = Path(tempfile.mkdtemp(prefix="folder-probe-", dir=output))

    def in_powershell(text):
        """``text`` as a PowerShell string that means exactly itself."""
        return "'" + str(text).replace("'", "''") + "'"

    # Every open folder window, one to a line: the folder it shows, what is selected in it, what has the focus.
    list_windows = (
        "$shell = New-Object -ComObject Shell.Application; "
        "foreach ($window in $shell.Windows()) { "
        "try { $where = $window.Document.Folder.Self.Path } catch { $where = '' }; "
        "try { $selected = ($window.Document.SelectedItems() | ForEach-Object { $_.Path }) -join '|' } catch { $selected = '(could not be read)' }; "
        "try { $focused = $window.Document.FocusedItem.Path } catch { $focused = '(could not be read)' }; "
        "Write-Output ($where + [char]9 + $selected + [char]9 + $focused) }"
    )

    def windows_showing(folder):
        """(selected paths, focused path) for each open window that shows exactly ``folder``."""
        finished = subprocess.run(["powershell", "-NoProfile", "-Command", list_windows], capture_output=True, text=True, timeout=90)
        found = []
        for line in finished.stdout.splitlines():
            pieces = line.rstrip("\r\n").split("\t")
            if len(pieces) == 3 and pieces[0].lower() == str(folder).lower():
                found.append((pieces[1].split("|"), pieces[2]))
        return found

    def close_windows_showing(folder):
        close = (
            "$shell = New-Object -ComObject Shell.Application; "
            f"$folder = {in_powershell(folder)}; "
            "foreach ($window in @($shell.Windows())) { "
            "try { $where = $window.Document.Folder.Self.Path } catch { $where = '' }; "
            "if ($where -eq $folder) { $window.Quit() } }"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", close], capture_output=True, text=True, timeout=90)
        time.sleep(1.0)

    def tried(way, folder_name, file_name):
        folder = probe_home / folder_name
        folder.mkdir(exist_ok=True)
        story_file = folder / file_name
        story_file.write_bytes(b"not a real book")
        try:
            way(story_file)
        except Exception as problem:
            report.append(f"folder probe, {file_name!r} in {folder_name!r}: could not be asked for: {problem!r}")
            return
        showing = []
        selected = False
        end = time.monotonic() + 20
        while time.monotonic() < end and not selected:
            showing = windows_showing(folder)
            selected = any(str(story_file) in chosen for chosen, _focused in showing)
            if not selected:
                time.sleep(1.0)
        if selected:
            outcome = "the folder opened with the file selected"
        elif any(focused == str(story_file) for _chosen, focused in showing):
            # Seen each time a folder is shown for the first time, and whichever way Windows is asked: the file has the focus, which is where a screen reader lands, and is not highlighted.
            outcome = "the folder opened with the focus on the file, which was not selected"
        elif showing:
            outcome = f"the folder opened but the file has neither the selection nor the focus: {showing}"
        else:
            outcome = "NO window opened on the folder"
        report.append(f"folder probe, {file_name!r} in {folder_name!r}: {outcome}")
        close_windows_showing(folder)

    stuck = end_the_walk_if_stuck(600, "folder probe")
    try:
        # What Explorer answers when it ends, for the record.
        started = []
        real_popen = subprocess.Popen

        class NotingPopen(real_popen):
            def __init__(self, *arguments, **options):
                super().__init__(*arguments, **options)
                started.append(self)

        def the_programs_way(story_file):
            subprocess.Popen = NotingPopen
            try:
                browser.show_in_file_manager(story_file)
            finally:
                subprocess.Popen = real_popen

        names = (
            ("plain", "Plain story.epub"),
            ("plain", "A story, with a comma.epub"),
            ("plain", "Tom & Jerry.epub"),
            ("plain", "100% done.epub"),
            ("plain", "A story (part 1).epub"),
            ("with a comma, & more", "A story, part 1 & 2 (100% done).epub"),
        )
        for folder_name, file_name in names:
            tried(the_programs_way, folder_name, file_name)
        statuses = []
        for process in started:
            try:
                statuses.append(process.wait(timeout=20))
            except subprocess.TimeoutExpired:
                statuses.append("still running")
        report.append(f"folder probe: programs started along the way: {len(started)}; what each answered on ending: {statuses}")
    except Exception:
        report.append("folder probe: FAILED\n" + traceback.format_exc(limit=4))
    finally:
        stuck.cancel()


def rescan_through_the_library_menu(window):
    """Library > Rescan Library Folders for real in the main window, after a story has been marked adult and abandoned in the story list: whether the rescan ends, what the line under the list says, and whether the marks are still on the story. A rescan wiped them until 2.20.36. Last but one in the walk: the adult story leaves the list."""
    from ficary.library.index import LibraryIndex

    panel = window.library_panel
    stuck = end_the_walk_if_stuck(180, "rescan through the Library menu")
    try:
        panel.reload()
        title = panel._rows[0].title
        panel._toggle_story_abandoned(next(row for row in panel._rows if row.title == title))
        panel._toggle_story_adult(next(row for row in panel._rows if row.title == title))
        window._on_rescan_library_menu(None)
        end = time.monotonic() + 120
        while panel._rescan_running and time.monotonic() < end:
            wait_for_input(0.2)
        entry = next(
            entry for _url, entry in LibraryIndex.load().stories_in(library_root.resolve())
            if entry.get("title") == title
        )
        ended = "ended" if not panel._rescan_running else "was STILL RUNNING after 2 minutes"
        report.append(
            f"rescan through the Library menu: {ended}; the line says {panel.count_ctrl.GetLabel()!r}; "
            f"{title!r} adult={entry.get('adult')!r}, abandoned={'yes' if entry.get('abandoned_at') else 'NO'}"
        )
    except Exception:
        report.append("rescan through the Library menu: FAILED\n" + traceback.format_exc(limit=4))
    finally:
        stuck.cancel()


rescan_through_the_library_menu(main_window)
folder_window_on_windows()

(output / "sizes.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
print("\n".join(report))
main_window._clip_timer.Stop()
main_window.Destroy()
settle(0.3)
