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


def wait_for_input(seconds):
    """Let the window take key presses and mouse clicks for a while. ``settle`` cannot be used for this: wx.SafeYield switches every window off while it runs, so input sent meanwhile is thrown away."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        wx.GetApp().Yield(True)
        time.sleep(0.03)


def press_keys(simulator, key_code, modifiers, xdotool_name):
    """Press a key as a person would. Off Windows, xdotool does it where it is installed: wx's own simulator cannot send the Applications key there."""
    import shutil

    if wx.Platform != "__WXMSW__" and shutil.which("xdotool"):
        subprocess.run(["xdotool", "key", xdotool_name], check=False)
        return
    simulator.Char(key_code, modifiers)


def story_menu_by_real_input(window):
    """Whether real key presses and mouse clicks reach the story list as requests for a story's menu: Shift+F10, the Applications key, a right click on a story, and one on the blank space under the stories, which should ask for nothing. No menu is shown; a stand-in notes each request. The report also says where the focus was, since keys go to whatever has it."""
    panel = window.library_panel
    story_list = panel.list_ctrl
    asked = []

    def note_the_request(menu, position):
        asked.append(position)
        return wx.ID_NONE

    panel._ask_menu = note_the_request
    try:
        window.Raise()
        story_list.SetFocus()
        story_list.Select(0)
        story_list.Focus(0)
        settle()
        wait_for_input(0.5)
        simulator = wx.UIActionSimulator()

        def tried(name, action):
            before = len(asked)
            action()
            wait_for_input(1.0)
            requests = asked[before:]
            if not requests:
                outcome = "no menu asked for"
            else:
                where = "at the mouse" if requests[0] is None else "under the row"
                outcome = f"{len(requests)} menu asked for, {where}"
            report.append(f"real input, {name}: {outcome}; cursor on row {story_list.GetFirstSelected()}; focus on {describe_focus(window)}")

        def right_click_at(point):
            simulator.MouseMove(point.x, point.y)
            simulator.MouseClick(wx.MOUSE_BTN_RIGHT)

        # The mouse first: a click in the window is also what makes it the one the keyboard goes to.
        third = story_list.GetItemRect(2)
        on_the_third_story = story_list.ClientToScreen(wx.Point(third.x + 40, third.y + third.height // 2))
        tried("right click on the third story", lambda: right_click_at(on_the_third_story))
        last = story_list.GetItemRect(story_list.GetItemCount() - 1)
        under_the_stories = story_list.ClientToScreen(wx.Point(last.x + 40, last.y + last.height + 60))
        tried("right click on blank space under the stories", lambda: right_click_at(under_the_stories))
        second = story_list.GetItemRect(1)
        on_the_second_story = story_list.ClientToScreen(wx.Point(second.x + 40, second.y + second.height // 2))
        simulator.MouseMove(on_the_second_story.x, on_the_second_story.y)
        simulator.MouseClick(wx.MOUSE_BTN_LEFT)
        wait_for_input(0.5)
        tried("Shift+F10 on the second story", lambda: press_keys(simulator, wx.WXK_F10, wx.MOD_SHIFT, "shift+F10"))
        tried("Applications key on the second story", lambda: press_keys(simulator, wx.WXK_WINDOWS_MENU, wx.MOD_NONE, "Menu"))
    finally:
        del panel._ask_menu


# The main window, the Add Story window and the Library window.
walk("main-window", lambda: main_window, keep=True)
try:
    story_menu(main_window)
    story_menu_by_real_input(main_window)
except Exception:
    report.append("main-window-story-menu: FAILED\n" + traceback.format_exc(limit=4))
walk("add-story-window", lambda: main_window.add_story_frame, keep=True, then=audiobook_format)
main_window.add_story_frame.Hide()
main_window._on_library_menu(None)
settle()
walk("library-window", lambda: main_window._library_frame, keep=True)

# The library's own windows and dialogs.
from ficary.library.browser import LibraryBrowserFrame  # noqa: E402
from ficary.library.gui import AbandonedStoriesDialog, ReorganizePreviewDialog, ReviewDialog  # noqa: E402
from ficary.library.index import LibraryIndex  # noqa: E402
from ficary.library.reorganizer import MoveOp  # noqa: E402

library_window = main_window._library_frame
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

# Each site's search window.
from ficary.gui_search import SearchFrame  # noqa: E402

for _accelerator, site_key, spec_function, _label in main_window._SEARCH_MENU_ITEMS:
    walk(f"search-{site_key}", lambda site_key=site_key, spec_function=spec_function: SearchFrame(main_window, site_key, spec_function()))

# The watchlist and its two Add dialogs.
from ficary import gui_watchlist  # noqa: E402

walk("watchlist", lambda: gui_watchlist.WatchlistFrame(main_window))
walk("add-url-watch", lambda: gui_watchlist.AddURLWatchDialog(main_window, gui_watchlist.WATCH_TYPE_STORY, channels=["Status pane", "Email"]))
walk("add-search-watch", lambda: gui_watchlist.AddSearchWatchDialog(main_window, channels=["Status pane", "Email"]))

# The reader and its bookmarks.
from ficary.reader.gui import ReaderFrame, _BookmarksDialog  # noqa: E402
from ficary.reader.source import StorySource  # noqa: E402

reader_source = StorySource.from_file(books[0], url="https://www.fanfiction.net/s/1001/1/", title="The Long Road Home", author="Someone Writes")
reader = walk("reader", lambda: ReaderFrame(main_window, main_window.prefs, reader_source), keep=True)
bookmarks = [
    SimpleNamespace(name="Where I stopped", chapter_number=3, excerpt="The wind came off the ridge"),
    SimpleNamespace(name="Good bit", chapter_number=7, excerpt=""),
]
walk("reader-bookmarks", lambda: _BookmarksDialog(reader or main_window, bookmarks))
if reader is not None:
    reader.Destroy()

# The soundscape editor.
from ficary.soundscape.editor import SoundscapeEditorDialog  # noqa: E402

walk("soundscape-editor", lambda: SoundscapeEditorDialog(main_window))

(output / "sizes.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
print("\n".join(report))
library_window.Destroy()
main_window._clip_timer.Stop()
main_window.Destroy()
settle(0.3)
