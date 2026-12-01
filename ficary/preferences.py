"""Unified Preferences dialog.

Before this dialog existed, preferences were scattered across the main
download form (format, name template, output dir, HR-as-stars, strip
notes, speech rate, attribution backend/size), the View menu (log
level, save log to file), the File menu (warn before closing), and
the Library dialog. A handful of keys — ``check_updates``, the
Pushover/Discord/email notification credentials, the watchlist poll
interval — had no GUI at all and required editing ``settings.ini``
by hand.

This dialog consolidates those knobs into one tabbed window reachable
from ``Edit → Preferences`` (Ctrl+,). Values mirrored on the main form
(format, filename template, output dir, scene-break marker, strip
notes, speech rate, attribution) are written back to both the
persistent pref *and* the live form control so a change takes effect
immediately without requiring a restart.

The Watchlist tab drives ``KEY_WATCH_AUTOPOLL`` and
``KEY_WATCH_POLL_INTERVAL_S``; flipping either triggers
:meth:`MainFrame.apply_preferences`, which calls
``WatchlistPoller.reconfigure()`` so the poll thread starts, stops, or
picks up the new interval without requiring an app restart.
"""

from __future__ import annotations

import logging

import threading

import wx
from .gui_layout import fit_to_contents
from wx.lib import scrolledpanel

from . import attribution as _attribution_module
from . import prefs as _p
from .library import template as _library_template


logger = logging.getLogger(__name__)


_FORMAT_CHOICES = ["epub", "html", "txt", "audio"]

# Under the Library tab's path template.
_TEMPLATE_HINT = (
    "Placeholders: {fandom} {title} {author} {ext} {rating} {status}. "
    "Forward slashes separate path components."
)

# HTML title-page layouts for the "Default HTML layout" choice. Values
# mirror exporters.HTML_STYLES; the parallel labels are what the
# wx.Choice displays (index maps back to the value on save).
_HTML_STYLE_VALUES = ["modern", "classic"]
_HTML_STYLE_LABELS = [
    "Modern — heading and metadata table",
    "Classic — plain legacy-downloader layout",
]

# Per-chapter note blocks (AO3 Chapter Summary / Notes / End Notes).
# Values mirror exporters.CHAPTER_NOTES_MODES; same value/label scheme
# as the HTML-layout choice above.
_CHAPTER_NOTES_VALUES = ["keep", "collapse", "omit"]
_CHAPTER_NOTES_LABELS = [
    "Keep them in the chapter",
    "Collapse them (HTML output only)",
    "Leave them out entirely",
]
_LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"]

# (seconds, display label) pairs for the watchlist poll-interval
# dropdown. All presets are >= watchlist.MIN_POLL_INTERVAL_S so the
# runtime clamp in WatchlistPoller never modifies what the dialog
# wrote — the 15-minute floor here is a UX choice (faster than
# 15 min is site-abusive for even modest watchlists), not the
# safety floor.
_WATCH_INTERVAL_PRESETS: list[tuple[int, str]] = [
    (15 * 60, "15 minutes"),
    (30 * 60, "30 minutes"),
    (60 * 60, "1 hour"),
    (2 * 60 * 60, "2 hours"),
    (4 * 60 * 60, "4 hours"),
    (8 * 60 * 60, "8 hours"),
    (12 * 60 * 60, "12 hours"),
    (24 * 60 * 60, "24 hours"),
]
_DEFAULT_WATCH_PRESET_INDEX = next(
    i for i, (secs, _label) in enumerate(_WATCH_INTERVAL_PRESETS)
    if secs == 60 * 60
)

_PUSHOVER_HELP = (
    "Pushover delivers watchlist alerts to your phone. Create an "
    "application at https://pushover.net/apps/build to get an API "
    "token; your user key is shown on your Pushover dashboard. Leave "
    "both blank to disable."
)
_DISCORD_HELP = (
    "Discord webhook URL — server channel settings → Integrations → "
    "Webhooks → New Webhook. Leave blank to disable."
)
_EMAIL_HELP = (
    "Recipient address for watchlist email alerts. Uses the same SMTP "
    "credentials as 'Send to Kindle' (configured via CLI "
    "--send-to-kindle). Leave blank to disable."
)


class _DraftPrefs:
    """A read-only preferences view over unsaved dialog values.

    Lets a connection test run against what is typed in the dialog
    without committing it. Only ``get`` is needed: everything that
    reads configuration goes through it.
    """

    def __init__(self, values: dict):
        self._values = dict(values)

    def get(self, key, default=None):
        value = self._values.get(key)
        return value if value not in (None, "") else default

    def get_bool(self, key, default: bool = False) -> bool:
        return bool(self._values.get(key, default))


class _ScrollingPage(scrolledpanel.ScrolledPanel):
    """A notebook page that scrolls when its content is taller than the
    dialog.

    Preferences pages grew past the shipped 640x520 dialog, and a plain
    ``wx.Panel`` simply clips: the AO3 cookie and the newer site
    credential fields ended up at zero height with no way to reach
    them. ``ScrolledPanel`` also scrolls the focused child into view,
    so tabbing (and a screen reader following focus) reaches every
    field.
    """

    def __init__(self, parent):
        super().__init__(parent, style=wx.TAB_TRAVERSAL | wx.VSCROLL)

    def setup_scrolling(self) -> None:
        self.SetupScrolling(scroll_x=False, scroll_y=True, scrollToTop=False)
        # Keep the dialog from being resized narrower than the widest
        # control; horizontal clipping has no scrollbar to recover it.
        best = self.GetSizer().GetMinSize()
        self.SetMinSize((best.width, -1))


class PreferencesDialog(wx.Dialog):
    """Tabbed preferences dialog. Opens non-modally friendly (standard
    modal dialog with OK/Cancel). The owning MainFrame is responsible
    for syncing live UI controls after OK — see ``apply_to_main_frame``.
    """

    def __init__(self, parent, prefs, main_frame=None, *, page=None):
        """``page`` names a tab to open on ("library", for Library > Library Settings); the first tab otherwise."""
        super().__init__(
            parent, title="Preferences",
            size=(640, 520),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.prefs = prefs
        self.main_frame = main_frame
        # Bumped per Fetch libraries click so a slow reply from a server
        # the user has since changed cannot repopulate the controls.
        self._abs_fetch_generation = 0

        self._build_ui()
        self._load_values()
        fit_to_contents(self, (640, 520))
        if page == "library":
            self.notebook.SetSelection(self._library_page_number)
        self.Centre()

    # ── UI construction ─────────────────────────────────────────

    def _build_ui(self):
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.notebook = wx.Notebook(panel)
        self.notebook.AddPage(self._build_general_tab(), "&General")
        # What the Library window set until it went (2026-12-01).
        self._library_page_number = self.notebook.GetPageCount()
        self.notebook.AddPage(self._build_library_tab(), "L&ibrary")
        self.notebook.AddPage(self._build_downloads_tab(), "&Downloads")
        self.notebook.AddPage(self._build_audiobook_tab(), "&Audiobook")
        self.notebook.AddPage(self._build_audiobookshelf_tab(), "Audio&bookshelf")
        self.notebook.AddPage(self._build_notifications_tab(), "&Notifications")
        self.notebook.AddPage(self._build_watchlist_tab(), "&Watchlist")
        self.notebook.AddPage(self._build_logging_tab(), "&Logging")
        sizer.Add(self.notebook, 1, wx.EXPAND | wx.ALL, 8)

        btn_row = wx.StdDialogButtonSizer()
        ok_btn = wx.Button(panel, wx.ID_OK, "&OK")
        ok_btn.SetDefault()
        cancel_btn = wx.Button(panel, wx.ID_CANCEL, "&Cancel")
        btn_row.AddButton(ok_btn)
        btn_row.AddButton(cancel_btn)
        btn_row.Realize()
        sizer.Add(btn_row, 0, wx.EXPAND | wx.ALL, 8)

        panel.SetSizer(sizer)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

    def _labeled_row(self, parent, label, factory, *, help_text=None):
        """Create ``label`` and then the control, returning
        ``(row_sizer, ctrl)``.

        The StaticText MUST be constructed before the control: MSAA on
        Windows infers a control's accessible name from the nearest
        *preceding* StaticText sibling in creation order. The previous
        helper took an already-created control and made its label
        afterwards, so NVDA read every field with the prior row's
        label (or a help paragraph), and the first field on each tab
        with no label at all. ``MoveAfterInTabOrder`` only rewires the
        tab chain, not the sibling order MSAA walks, so it never fixed
        this. ``factory`` is called with ``parent`` and returns the
        control; ``help_text`` becomes the control's SetHelpText.
        """
        static = wx.StaticText(parent, label=label)
        ctrl = factory(parent)
        if help_text:
            ctrl.SetHelpText(help_text)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(static, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        row.Add(ctrl, 1, wx.ALIGN_CENTER_VERTICAL)
        return row, ctrl

    def _add_help_text(self, sizer, parent, text):
        """Wrapped small-print explanatory text below a field group."""
        st = wx.StaticText(parent, label=text)
        st.Wrap(560)
        font = st.GetFont()
        font.SetPointSize(max(8, font.GetPointSize() - 1))
        st.SetFont(font)
        sizer.Add(st, 0, wx.EXPAND | wx.ALL, 4)

    # ── Tabs ────────────────────────────────────────────────────

    def _build_general_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self._add_help_text(
            sizer, panel,
            "Downloads are saved to your library folder and sorted into "
            "fandom subfolders. Set it on the Library tab, along with the "
            "optional separate adult-library folder.",
        )

        # Filename template
        row, self.name_template_ctrl = self._labeled_row(
            panel, "Default &filename template:", wx.TextCtrl,
        )
        self.name_template_ctrl.SetName("Default filename template")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            "Placeholders: {title}, {author}, {fandom}. Extension is "
            "appended automatically based on the chosen format.",
        )

        sizer.AddSpacer(8)

        self.check_updates_ctrl = wx.CheckBox(
            panel, label="Check for &updates automatically on launch",
        )
        self.check_updates_ctrl.SetName(
            "Check for updates automatically on launch"
        )
        sizer.Add(self.check_updates_ctrl, 0, wx.ALL, 6)

        # Alt+H: the other letters of "library" and "chapters" are taken
        # on this page or by the tabs.
        self.check_stories_ctrl = wx.CheckBox(
            panel, label="Check the library for new c&hapters on launch",
        )
        self.check_stories_ctrl.SetName(
            "Check the library for new chapters on launch"
        )
        self.check_stories_ctrl.SetToolTip(
            "When Ficary opens, ask each site how many chapters the stories "
            "not checked in the last day now have, and say in the status "
            "pane how many have new chapters. Nothing is downloaded; "
            "Library > Download New Chapters does that."
        )
        sizer.Add(self.check_stories_ctrl, 0, wx.ALL, 6)

        self.announce_ctrl = wx.CheckBox(
            panel, label="Have your screen &reader say when a download finishes",
        )
        self.announce_ctrl.SetName(
            "Have your screen reader say when a download finishes"
        )
        self.announce_ctrl.SetToolTip(
            "Your screen reader says when a download, a library update or "
            "an audiobook finishes, and when the check at launch finds "
            "new chapters, wherever you are working. It also says what "
            "was done to a story from the library list: that its path was "
            "copied, that it was deleted. Only ever through a "
            "screen reader, never the computer's own voice."
        )
        sizer.Add(self.announce_ctrl, 0, wx.ALL, 6)

        self.confirm_close_ctrl = wx.CheckBox(
            panel, label="&Warn before closing during an active download",
        )
        self.confirm_close_ctrl.SetName(
            "Warn before closing during an active download"
        )
        sizer.Add(self.confirm_close_ctrl, 0, wx.ALL, 6)

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_downloads_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        row, self.format_ctrl = self._labeled_row(
            panel, "Default &format:",
            lambda p: wx.Choice(p, choices=_FORMAT_CHOICES),
        )
        self.format_ctrl.SetName("Default format")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.html_style_ctrl = self._labeled_row(
            panel, "Default &HTML layout:",
            lambda p: wx.Choice(p, choices=_HTML_STYLE_LABELS),
            help_text=(
                "Applies to HTML output only. 'Classic' reproduces the "
                "plain title page and bare page title of legacy fanfic "
                "downloaders; chapter text is identical either way."
            ),
        )
        self.html_style_ctrl.SetName("Default HTML layout")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.chapter_notes_ctrl = self._labeled_row(
            panel, "AO3 chapter &notes (summaries, notes, end notes):",
            lambda p: wx.Choice(p, choices=_CHAPTER_NOTES_LABELS),
            help_text=(
                "AO3 attaches structured note blocks to chapters — authors "
                "use them for warnings, glossaries, and footnotes, but also "
                "for chatter. 'Collapse' tucks each block behind a collapsed "
                "disclosure in HTML output (EPUB/TXT/audio keep them "
                "inline). 'Leave them out' removes them everywhere, "
                "including audiobook narration."
            ),
        )
        self.chapter_notes_ctrl.SetName("AO3 chapter notes handling")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        sizer.AddSpacer(8)

        self.hr_stars_ctrl = wx.CheckBox(
            panel,
            label=(
                "Mark scene &breaks clearly by default "
                "(* * * in text, a silence pause in audiobooks)"
            ),
        )
        self.hr_stars_ctrl.SetName(
            "Mark scene breaks clearly by default — asterisks in text "
            "output, silence pause in audiobook output"
        )
        sizer.Add(self.hr_stars_ctrl, 0, wx.ALL, 6)

        self.strip_notes_ctrl = wx.CheckBox(
            panel, label="&Strip author's notes (A/N paragraphs) by default",
        )
        self.strip_notes_ctrl.SetName(
            "Strip author's notes by default"
        )
        sizer.Add(self.strip_notes_ctrl, 0, wx.ALL, 6)

        self.fichub_ctrl = wx.CheckBox(
            panel,
            label="Fast fanfiction.net download via Fic&Hub (may lag latest chapters)",
        )
        self.fichub_ctrl.SetName(
            "Fast fanfiction.net download via FicHub. Pulls the bulk of a "
            "fic in one request instead of the slow per-chapter crawl, then "
            "tops up any newer chapters. May lag the source by a few "
            "chapters; ignored for updates; falls back to a normal download "
            "if FicHub doesn't have the fic."
        )
        sizer.Add(self.fichub_ctrl, 0, wx.ALL, 6)

        self.merge_series_ctrl = wx.CheckBox(
            panel,
            label="Com&bine a series into one book (instead of one file per part)",
        )
        self.merge_series_ctrl.SetName(
            "Combine a series into one book instead of one file per part. "
            "Applies to AO3 and Literotica series URLs."
        )
        sizer.Add(self.merge_series_ctrl, 0, wx.ALL, 6)

        self.cf_solve_ctrl = wx.CheckBox(
            panel,
            label="Use the Cloudflare so&lver when a download is blocked (opens a browser)",
        )
        self.cf_solve_ctrl.SetName(
            "When a site serves a Cloudflare challenge that blocks the "
            "download (such as AO3 'shields up'), open a real Chromium "
            "window to clear it, then reuse the result for 24 hours. "
            "First install it with the Optional Features button below "
            "('Cloudflare challenge solver'), then fully restart ficary."
        )
        sizer.Add(self.cf_solve_ctrl, 0, wx.ALL, 6)

        feat_btn = wx.Button(panel, label="O&ptional Features...")
        feat_btn.SetName(
            "Optional Features — install the Cloudflare solver, EPUB, "
            "audiobook, and other add-ons"
        )
        feat_btn.Bind(wx.EVT_BUTTON, self._on_open_optional_features)
        sizer.Add(feat_btn, 0, wx.LEFT | wx.BOTTOM, 6)

        sizer.AddSpacer(8)

        # Optional per-site session cookies — set-once secrets, so they
        # live here rather than cluttering the main window. Password-
        # styled; stored plain-text in prefs like the other secrets.
        # Short accessible name matching the visible label; the long
        # explanation goes in SetHelpText, never the name.
        def _cookie(p):
            return wx.TextCtrl(p, style=wx.TE_PASSWORD)

        def _plain(p):
            # Not a secret (and TE_PASSWORD reads as dots to a screen
            # reader), so the AO3 User-Agent gets a normal text field.
            return wx.TextCtrl(p)

        row, self.webnovel_cookie_ctrl = self._labeled_row(
            panel, "Webno&vel.com cookie:", _cookie,
            help_text=(
                "Paste a logged-in browser Cookie header to download "
                "chapters you have unlocked; leave blank for free chapters "
                "only. Stored locally; coins are never spent."
            ),
        )
        self.webnovel_cookie_ctrl.SetName("Webnovel.com cookie")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.ao3_cookie_ctrl = self._labeled_row(
            panel, "A&O3 cookie:", _cookie,
            help_text=(
                "Paste a logged-in browser Cookie header to download "
                "restricted works and your private bookmarks / "
                "marked-for-later; leave blank for anonymous access. "
                "Stored locally."
            ),
        )
        self.ao3_cookie_ctrl.SetName("AO3 cookie")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.ao3_user_agent_ctrl = self._labeled_row(
            panel, "AO3 User-A&gent:", _plain,
            help_text=(
                "The browser User-Agent that goes with the AO3 cookie "
                "above. Only needed when AO3 has Cloudflare 'shields up' "
                "and blocks downloads: copy your browser's User-Agent and "
                "its cf_clearance cookie from the same session so the "
                "cookie validates. Leave blank otherwise."
            ),
        )
        self.ao3_user_agent_ctrl.SetName("AO3 User-Agent")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.scribblehub_cookie_ctrl = self._labeled_row(
            panel, "Scr&ibbleHub cookie:", _cookie,
            help_text=(
                "Paste a browser Cookie header to get past Cloudflare and, "
                "when logged in, download members-only and mature chapters; "
                "leave blank to rely on the Cloudflare solver. Stored "
                "locally."
            ),
        )
        self.scribblehub_cookie_ctrl.SetName("ScribbleHub cookie")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.subscribestar_cookie_ctrl = self._labeled_row(
            panel, "S&ubscribeStar cookie:", _cookie,
            help_text=(
                "Paste a logged-in browser Cookie header to download a "
                "creator's posts (the feed is subscriber-only, so this is "
                "required). Stored locally."
            ),
        )
        self.subscribestar_cookie_ctrl.SetName("SubscribeStar cookie")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.storiesonline_cookie_ctrl = self._labeled_row(
            panel, "S&toriesOnline cookie:", _cookie,
            help_text=(
                "Paste a Cookie header from a browser signed in to "
                "StoriesOnline (a free account is enough) to download whole "
                "stories; without it the site shows only the start of one. "
                "Stored locally."
            ),
        )
        self.storiesonline_cookie_ctrl.SetName("StoriesOnline cookie")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        self._add_help_text(
            sizer, panel,
            "These set the defaults that load on launch. Format, filename, "
            "and Save-to still live on the main window; FicHub, Combine "
            "series, and the site cookies moved here since they're set "
            "once and left alone.",
        )

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_audiobook_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        row, self.speech_rate_ctrl = self._labeled_row(
            panel, "Default speech &rate (%):",
            lambda p: wx.SpinCtrl(p, min=-50, max=100, initial=0, size=(90, -1)),
            help_text=(
                "Integer percent delta applied to every TTS call. "
                "-20 is 20% slower, +30 is 30% faster."
            ),
        )
        self.speech_rate_ctrl.SetName("Default speech rate percent")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            "Integer percent delta applied to every TTS call. "
            "-20 is 20% slower, +30 is 30% faster.",
        )

        sizer.AddSpacer(8)

        self._attribution_choices = list(_attribution_module.available())
        display_labels = [
            _attribution_module.BACKENDS[b]["display"]
            for b in self._attribution_choices
        ]
        row, self.attribution_ctrl = self._labeled_row(
            panel, "Default &attribution backend:",
            lambda p: wx.Choice(p, choices=display_labels),
        )
        self.attribution_ctrl.SetName("Default attribution backend")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.attribution_size_ctrl = self._labeled_row(
            panel, "Default model &size (BookNLP only):", wx.TextCtrl,
        )
        self.attribution_size_ctrl.SetName(
            "Default attribution model size (blank = default)"
        )
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            "Leave blank to use the backend's default. BookNLP accepts "
            "'small' or 'big'; other backends ignore this field. "
            "When a backend isn't installed, audiobook renders fall "
            "back to the builtin attributor automatically.",
        )

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_audiobookshelf_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self._add_help_text(
            sizer, panel,
            "Upload finished audiobooks (M4B) to an Audiobookshelf "
            "server. The token is a plain API key from your ABS user "
            "page — stored as-is, like the other credentials here. "
            "Fill in the server and token, then Fetch libraries to pick "
            "a target.",
        )

        row, self.abs_url_ctrl = self._labeled_row(
            panel, "Server &URL:", wx.TextCtrl,
        )
        self.abs_url_ctrl.SetName("Audiobookshelf server URL")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.abs_token_ctrl = self._labeled_row(
            panel, "API &token:",
            lambda p: wx.TextCtrl(p, style=wx.TE_PASSWORD),
        )
        self.abs_token_ctrl.SetName("Audiobookshelf API token")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        self.abs_fetch_btn = wx.Button(panel, label="&Fetch libraries")
        self.abs_fetch_btn.SetName("Fetch Audiobookshelf libraries")
        self.abs_fetch_btn.Bind(wx.EVT_BUTTON, self._on_abs_fetch_libraries)
        sizer.Add(self.abs_fetch_btn, 0, wx.ALL, 6)

        self._abs_library_ids: list[str] = []
        row, self.abs_library_ctrl = self._labeled_row(
            panel, "&Library:", lambda p: wx.Choice(p, choices=[]),
        )
        self.abs_library_ctrl.SetName("Audiobookshelf library")
        self.abs_library_ctrl.Bind(wx.EVT_CHOICE, self._on_abs_library_pick)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        self._abs_folder_ids: list[str] = []
        row, self.abs_folder_ctrl = self._labeled_row(
            panel, "F&older:", lambda p: wx.Choice(p, choices=[]),
        )
        self.abs_folder_ctrl.SetName("Audiobookshelf folder")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        # Cache of the last fetch so a library pick can repopulate folders
        # without another network call.
        self._abs_libraries: list[dict] = []
        self.abs_status = wx.StaticText(panel, label="")
        self.abs_status.SetName("Audiobookshelf status")
        sizer.Add(self.abs_status, 0, wx.EXPAND | wx.ALL, 6)

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _on_abs_fetch_libraries(self, event):
        """Ask the server for its libraries, using the draft settings.

        Two things this must not do: write the edited URL and token into
        the saved preferences (Cancel would then leave the new server
        active), and run the request on the GUI thread (an unreachable
        server froze the window, keyboard and screen reader for the full
        30-second timeout).
        """
        draft = _DraftPrefs({
            _p.KEY_ABS_URL: self.abs_url_ctrl.GetValue().strip(),
            _p.KEY_ABS_TOKEN: self.abs_token_ctrl.GetValue().strip(),
        })
        self._abs_fetch_generation += 1
        generation = self._abs_fetch_generation
        self.abs_fetch_btn.Disable()
        self.abs_status.SetLabel("Contacting the server...")
        threading.Thread(
            target=self._abs_fetch_worker, args=(draft, generation),
            daemon=True, name="ficary-abs-fetch",
        ).start()

    def _abs_fetch_worker(self, draft, generation) -> None:
        """WORKER THREAD. Only touches the frozen draft settings."""
        from .audiobookshelf import ABSConfigError, list_libraries

        try:
            libraries = list_libraries(draft)
        except ABSConfigError as exc:
            wx.CallAfter(self._on_abs_fetch_failed, generation, str(exc))
            return
        except Exception as exc:
            wx.CallAfter(
                self._on_abs_fetch_failed, generation,
                f"Couldn't reach the server: {exc}",
            )
            return
        wx.CallAfter(self._on_abs_fetch_done, generation, libraries)

    def _abs_fetch_current(self, generation) -> bool:
        """True while this dialog is alive and no newer fetch started."""
        if not self:
            return False
        return generation == self._abs_fetch_generation

    def _on_abs_fetch_failed(self, generation, message) -> None:
        if not self._abs_fetch_current(generation):
            return
        self.abs_fetch_btn.Enable()
        self.abs_status.SetLabel(message)

    def _on_abs_fetch_done(self, generation, libraries) -> None:
        if not self._abs_fetch_current(generation):
            return
        self.abs_fetch_btn.Enable()
        self._abs_libraries = libraries
        self._abs_library_ids = [lib["id"] for lib in libraries]
        self.abs_library_ctrl.Set([lib["name"] for lib in libraries] or ["(none)"])
        if libraries:
            self.abs_library_ctrl.SetSelection(0)
            self._on_abs_library_pick(None)
        self.abs_status.SetLabel(
            f"Found {len(libraries)} library(ies)."
        )

    def _on_abs_library_pick(self, event):
        idx = self.abs_library_ctrl.GetSelection()
        if not (0 <= idx < len(self._abs_libraries)):
            return
        folders = self._abs_libraries[idx].get("folders", [])
        self._abs_folder_ids = [f["id"] for f in folders]
        self.abs_folder_ctrl.Set(
            [f["fullPath"] or f["id"] for f in folders] or ["(default)"]
        )
        if folders:
            self.abs_folder_ctrl.SetSelection(0)

    def _build_notifications_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self._add_help_text(
            sizer, panel,
            "Credentials used by the watchlist to alert you about new "
            "chapters, new works from followed authors, and new "
            "matches for saved searches. Leave a channel blank to "
            "disable it.",
        )

        # Labels carry the service name as a prefix so a screen
        # reader landing on "Pushover user key edit blank" already
        # knows which service it's configuring without having to
        # remember a separately-spoken section header. Section-
        # header StaticTexts are gone for the same reason: MSAA
        # treated the previous headers as label candidates for the
        # first following edit, which hijacked the real label.
        sizer.AddSpacer(6)

        row, self.pushover_token_ctrl = self._labeled_row(
            panel, "Pushover API &token:", wx.TextCtrl,
            help_text=_PUSHOVER_HELP,
        )
        self.pushover_token_ctrl.SetName("Pushover API token")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.pushover_user_ctrl = self._labeled_row(
            panel, "Pushover user &key:", wx.TextCtrl,
            help_text=_PUSHOVER_HELP,
        )
        self.pushover_user_ctrl.SetName("Pushover user key")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(sizer, panel, _PUSHOVER_HELP)

        sizer.AddSpacer(8)
        row, self.discord_webhook_ctrl = self._labeled_row(
            panel, "Discord &webhook URL:", wx.TextCtrl,
            help_text=_DISCORD_HELP,
        )
        self.discord_webhook_ctrl.SetName("Discord webhook URL")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(sizer, panel, _DISCORD_HELP)

        sizer.AddSpacer(8)
        row, self.notify_email_ctrl = self._labeled_row(
            panel, "Notification &email address:", wx.TextCtrl,
            help_text=_EMAIL_HELP,
        )
        self.notify_email_ctrl.SetName("Notification email address")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(sizer, panel, _EMAIL_HELP)

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_library_tab(self):
        """The library's settings, which were the Library window's (Ctrl+L) until that window went (2026-12-01). Its jobs are on the Library menu; this tab is what Library > Library Settings opens."""
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self._add_help_text(
            sizer, panel,
            "Where your stories are kept, and how their files are named "
            "and foldered. Import Existing Folder, Check All Stories for "
            "Updates, Reorganize Library and the rest are on the Library "
            "menu.",
        )

        # Each label is made before its box and the box before its button:
        # Windows names a box after the label made just before it.
        row, self.library_path_ctrl = self._labeled_row(
            panel, "Library &folder:", lambda p: wx.TextCtrl(p),
            help_text=(
                "The main folder Ficary keeps your stories in. New "
                "downloads are filed into fandom subfolders here."
            ),
        )
        self.library_path_ctrl.SetName("Library folder")
        browse = wx.Button(panel, label="&Browse...")
        browse.SetName("Browse for the library folder")
        browse.SetHelpText("Pick the library folder with a folder chooser.")
        browse.Bind(
            wx.EVT_BUTTON,
            lambda event: self._choose_folder_into(self.library_path_ctrl, "Choose library folder"),
        )
        row.Add(browse, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 6)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.library_adult_path_ctrl = self._labeled_row(
            panel, "A&dult library folder (optional):", lambda p: wx.TextCtrl(p),
            help_text=(
                "Optional separate location for adult-only downloads "
                "(Literotica, AFF, etc.). When set, those stories are saved "
                "here instead of an Adult subfolder inside your main "
                "library, and the story list shows or hides them on their "
                "own. Leave blank to keep them under <library>/Adult."
            ),
        )
        self.library_adult_path_ctrl.SetName("Adult library folder")
        adult_browse = wx.Button(panel, label="Bro&wse...")
        adult_browse.SetName("Browse for the adult library folder")
        adult_browse.SetHelpText("Pick the separate adult-library folder with a folder chooser.")
        adult_browse.Bind(
            wx.EVT_BUTTON,
            lambda event: self._choose_folder_into(self.library_adult_path_ctrl, "Choose separate adult-library folder"),
        )
        row.Add(adult_browse, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 6)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.library_template_ctrl = self._labeled_row(
            panel, "Path &template:", lambda p: wx.TextCtrl(p),
            help_text=(
                "How files are named and foldered inside the library, using "
                "fields like {fandom}, {title}, {author}, and {ext}. Use "
                "Reset to restore the default."
            ),
        )
        self.library_template_ctrl.SetName("Path template")
        reset = wx.Button(panel, label="&Reset")
        reset.SetName("Reset the path template")
        reset.SetHelpText("Restore the default path template.")
        reset.Bind(wx.EVT_BUTTON, lambda event: self.library_template_ctrl.SetValue(_library_template.DEFAULT_TEMPLATE))
        row.Add(reset, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 6)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(sizer, panel, _TEMPLATE_HINT)

        row, self.library_misc_ctrl = self._labeled_row(
            panel, "&Miscellaneous folder name:", lambda p: wx.TextCtrl(p),
            help_text=(
                "Folder name for stories whose fandom can't be determined, "
                "or crossovers that span several fandoms. Defaults to Misc."
            ),
        )
        self.library_misc_ctrl.SetName("Miscellaneous folder name")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        # A whole number of days; 9999 (about 27 years) is past the point
        # where anyone would want a story checked.
        row, self.library_abandoned_ctrl = self._labeled_row(
            panel, "Mark WIPs as &abandoned after (days; 0 = off):",
            lambda p: wx.SpinCtrl(p, min=0, max=9999, initial=0),
            help_text=(
                "When Import Existing Folder runs, unfinished stories whose "
                "file hasn't changed in this many days are marked abandoned "
                "and skipped in later update checks. Set 0 to turn this "
                "off. Around 730 (two years) is a reasonable starting point. "
                "Library > Manage Abandoned Stories (Ctrl+Shift+A) brings "
                "them back."
            ),
        )
        self.library_abandoned_ctrl.SetName("Abandoned-after threshold in days")
        sizer.Add(row, 0, wx.ALL, 6)

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _choose_folder_into(self, ctrl, title) -> None:
        """A folder chooser for one of the Library tab's folders, starting at the one in the box."""
        # No fallback to the home folder: on frozen builds that is the
        # program's own folder, so the chooser opened inside it. An empty
        # start lets the system pick a sensible place.
        with wx.DirDialog(self, title, defaultPath=ctrl.GetValue() or "") as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                ctrl.SetValue(dlg.GetPath())

    def _build_watchlist_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self._add_help_text(
            sizer, panel,
            "When enabled, ficary polls every watch on a schedule while "
            "the app is open and sends notifications for new chapters, "
            "new author works, and new search matches. Credentials come "
            "from the Notifications tab. Manage the list of watches "
            "from Watchlist → Manage watchlist (Ctrl+W).",
        )

        self.watch_autopoll_ctrl = wx.CheckBox(
            panel,
            label="&Automatically poll the watchlist while ficary is open",
        )
        self.watch_autopoll_ctrl.SetName(
            "Automatically poll the watchlist in the background"
        )
        sizer.Add(self.watch_autopoll_ctrl, 0, wx.ALL, 6)

        interval_labels = [label for _secs, label in _WATCH_INTERVAL_PRESETS]
        row, self.watch_interval_ctrl = self._labeled_row(
            panel, "Poll &interval:",
            lambda p: wx.Choice(p, choices=interval_labels),
        )
        self.watch_interval_ctrl.SetName("Poll interval")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            "The interval is also capped internally at 5 minutes — "
            "faster polling risks tripping FFN's captcha on moderately "
            "sized watchlists.",
        )

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_logging_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        row, self.log_level_ctrl = self._labeled_row(
            panel, "&Log level:",
            lambda p: wx.Choice(p, choices=_LOG_LEVELS),
        )
        self.log_level_ctrl.SetName("Log level")
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        self.log_to_file_ctrl = wx.CheckBox(
            panel, label="&Save log to file",
        )
        self.log_to_file_ctrl.SetName("Save log to file")
        sizer.Add(self.log_to_file_ctrl, 0, wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            "Rotating file (1 MB × 3 backups). Use 'Open log folder' "
            "from the View menu to reveal it.",
        )

        log_dir_row = wx.BoxSizer(wx.HORIZONTAL)
        log_dir_row.Add(
            wx.StaticText(panel, label="Log &folder:"),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6,
        )
        self.log_dir_ctrl = wx.TextCtrl(panel)
        self.log_dir_ctrl.SetName("Log folder")
        log_dir_row.Add(self.log_dir_ctrl, 1, wx.RIGHT, 4)
        log_browse_btn = wx.Button(panel, label="Br&owse...")
        log_browse_btn.Bind(wx.EVT_BUTTON, self._on_browse_log_dir)
        log_dir_row.Add(log_browse_btn, 0)
        sizer.Add(log_dir_row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            "Where to write the log file. Leave blank for the default "
            "(<portable>/logs). Point it at a synced or shared folder to "
            "make logs easy to hand off. Applied when you click OK; a bad "
            "or unwritable path falls back to the default.",
        )

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    # ── Load / save ────────────────────────────────────────────

    def _load_values(self):
        """Populate every control from the current prefs snapshot."""
        # Library
        self.library_path_ctrl.SetValue(self.prefs.get(_p.KEY_LIBRARY_PATH, "") or "")
        self.library_adult_path_ctrl.SetValue(self.prefs.get(_p.KEY_LIBRARY_ADULT_PATH, "") or "")
        self.library_template_ctrl.SetValue(
            self.prefs.get(_p.KEY_LIBRARY_PATH_TEMPLATE) or _library_template.DEFAULT_TEMPLATE
        )
        self.library_misc_ctrl.SetValue(
            self.prefs.get(_p.KEY_LIBRARY_MISC_FOLDER) or _library_template.DEFAULT_MISC_FOLDER
        )
        try:
            days = int(self.prefs.get(_p.KEY_LIBRARY_ABANDONED_AFTER_DAYS) or "0")
        except (TypeError, ValueError):
            days = 0
        self.library_abandoned_ctrl.SetValue(max(0, days))

        # General
        self.name_template_ctrl.SetValue(
            self.prefs.get(_p.KEY_NAME_TEMPLATE) or ""
        )
        self.check_updates_ctrl.SetValue(
            self.prefs.get_bool(_p.KEY_CHECK_UPDATES)
        )
        self.check_stories_ctrl.SetValue(
            self.prefs.get_bool(_p.KEY_CHECK_STORIES_AT_LAUNCH)
        )
        self.announce_ctrl.SetValue(
            self.prefs.get_bool(_p.KEY_ANNOUNCE_FINISHED)
        )
        self.confirm_close_ctrl.SetValue(
            self.prefs.get_bool(_p.KEY_CONFIRM_CANCEL_ON_CLOSE)
        )

        # Downloads
        fmt = (self.prefs.get(_p.KEY_FORMAT) or "epub").lower()
        if fmt in _FORMAT_CHOICES:
            self.format_ctrl.SetSelection(_FORMAT_CHOICES.index(fmt))
        else:
            self.format_ctrl.SetSelection(0)
        html_style = (self.prefs.get(_p.KEY_HTML_STYLE) or "modern").lower()
        if html_style in _HTML_STYLE_VALUES:
            self.html_style_ctrl.SetSelection(_HTML_STYLE_VALUES.index(html_style))
        else:
            self.html_style_ctrl.SetSelection(0)
        chapter_notes = (self.prefs.get(_p.KEY_CHAPTER_NOTES) or "keep").lower()
        if chapter_notes in _CHAPTER_NOTES_VALUES:
            self.chapter_notes_ctrl.SetSelection(
                _CHAPTER_NOTES_VALUES.index(chapter_notes)
            )
        else:
            self.chapter_notes_ctrl.SetSelection(0)
        self.hr_stars_ctrl.SetValue(self.prefs.get_bool(_p.KEY_HR_AS_STARS))
        self.strip_notes_ctrl.SetValue(self.prefs.get_bool(_p.KEY_STRIP_NOTES))
        self.fichub_ctrl.SetValue(self.prefs.get_bool(_p.KEY_FICHUB))
        self.cf_solve_ctrl.SetValue(self.prefs.get_bool(_p.KEY_CF_SOLVE))
        self.merge_series_ctrl.SetValue(
            self.prefs.get_bool(_p.KEY_MERGE_SERIES))
        self.webnovel_cookie_ctrl.SetValue(
            self.prefs.get(_p.KEY_WEBNOVEL_COOKIE) or "")
        self.ao3_cookie_ctrl.SetValue(self.prefs.get(_p.KEY_AO3_COOKIE) or "")
        self.ao3_user_agent_ctrl.SetValue(
            self.prefs.get(_p.KEY_AO3_USER_AGENT) or "")
        self.scribblehub_cookie_ctrl.SetValue(
            self.prefs.get(_p.KEY_SCRIBBLEHUB_COOKIE) or "")
        self.subscribestar_cookie_ctrl.SetValue(
            self.prefs.get(_p.KEY_SUBSCRIBESTAR_COOKIE) or "")
        self.storiesonline_cookie_ctrl.SetValue(
            self.prefs.get(_p.KEY_STORIESONLINE_COOKIE) or "")

        # Audiobook
        try:
            rate = int(self.prefs.get(_p.KEY_SPEECH_RATE) or "0")
        except (TypeError, ValueError):
            rate = 0
        self.speech_rate_ctrl.SetValue(max(-50, min(100, rate)))

        backend = (self.prefs.get(_p.KEY_ATTRIBUTION_BACKEND) or "builtin")
        if backend in self._attribution_choices:
            self.attribution_ctrl.SetSelection(
                self._attribution_choices.index(backend)
            )
        else:
            self.attribution_ctrl.SetSelection(0)
        self.attribution_size_ctrl.SetValue(
            self.prefs.get(_p.KEY_ATTRIBUTION_MODEL_SIZE) or ""
        )

        # Audiobookshelf
        self.abs_url_ctrl.SetValue(self.prefs.get(_p.KEY_ABS_URL) or "")
        self.abs_token_ctrl.SetValue(self.prefs.get(_p.KEY_ABS_TOKEN) or "")
        saved_lib = self.prefs.get(_p.KEY_ABS_LIBRARY_ID) or ""
        saved_folder = self.prefs.get(_p.KEY_ABS_FOLDER_ID) or ""
        if saved_lib:
            self._abs_library_ids = [saved_lib]
            self.abs_library_ctrl.Set([f"(saved: {saved_lib})"])
            self.abs_library_ctrl.SetSelection(0)
        if saved_folder:
            self._abs_folder_ids = [saved_folder]
            self.abs_folder_ctrl.Set([f"(saved: {saved_folder})"])
            self.abs_folder_ctrl.SetSelection(0)

        # Notifications
        self.pushover_token_ctrl.SetValue(
            self.prefs.get(_p.KEY_PUSHOVER_TOKEN) or ""
        )
        self.pushover_user_ctrl.SetValue(
            self.prefs.get(_p.KEY_PUSHOVER_USER) or ""
        )
        self.discord_webhook_ctrl.SetValue(
            self.prefs.get(_p.KEY_DISCORD_WEBHOOK) or ""
        )
        self.notify_email_ctrl.SetValue(
            self.prefs.get(_p.KEY_NOTIFY_EMAIL) or ""
        )

        # Watchlist
        self.watch_autopoll_ctrl.SetValue(
            self.prefs.get_bool(_p.KEY_WATCH_AUTOPOLL)
        )
        try:
            current_interval = int(
                self.prefs.get(_p.KEY_WATCH_POLL_INTERVAL_S)
                or _p.DEFAULT_WATCH_POLL_INTERVAL_S
            )
        except (TypeError, ValueError):
            current_interval = _p.DEFAULT_WATCH_POLL_INTERVAL_S
        preset_idx = next(
            (
                i for i, (secs, _label) in enumerate(_WATCH_INTERVAL_PRESETS)
                if secs == current_interval
            ),
            _DEFAULT_WATCH_PRESET_INDEX,
        )
        self.watch_interval_ctrl.SetSelection(preset_idx)

        # Logging
        level = (self.prefs.get(_p.KEY_LOG_LEVEL) or "INFO").upper()
        if level in _LOG_LEVELS:
            self.log_level_ctrl.SetSelection(_LOG_LEVELS.index(level))
        else:
            self.log_level_ctrl.SetSelection(_LOG_LEVELS.index("INFO"))
        self.log_dir_ctrl.SetValue(self.prefs.get(_p.KEY_LOG_DIR) or "")
        self.log_to_file_ctrl.SetValue(
            self.prefs.get_bool(_p.KEY_LOG_TO_FILE)
        )

    def _on_browse_log_dir(self, event):
        dlg = wx.DirDialog(
            self, "Choose log folder",
            defaultPath=self.log_dir_ctrl.GetValue() or "",
        )
        if dlg.ShowModal() == wx.ID_OK:
            self.log_dir_ctrl.SetValue(dlg.GetPath())
        dlg.Destroy()

    def _on_open_optional_features(self, event):
        # Same installer as the Edit-menu item, surfaced here too: the
        # cf-solve toggle above depends on it, so users look for it in
        # Preferences (and kept being told it was here).
        from .gui_dialogs import OptionalFeaturesDialog
        dlg = OptionalFeaturesDialog(self)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    def _on_ok(self, event):
        self._save()
        event.Skip()

    def _save(self):
        """Write every control's value to prefs, then ask the owning
        frame to re-sync its live UI. A lot of these keys are mirrored
        on the main form; without the sync step, _save_prefs() on app
        close would overwrite the pref with the stale form value.
        """
        # General
        self.prefs.set(_p.KEY_NAME_TEMPLATE, self.name_template_ctrl.GetValue())
        self.prefs.set_bool(
            _p.KEY_CHECK_UPDATES, self.check_updates_ctrl.GetValue(),
        )
        self.prefs.set_bool(
            _p.KEY_CHECK_STORIES_AT_LAUNCH, self.check_stories_ctrl.GetValue(),
        )
        self.prefs.set_bool(
            _p.KEY_ANNOUNCE_FINISHED, self.announce_ctrl.GetValue(),
        )
        self.prefs.set_bool(
            _p.KEY_CONFIRM_CANCEL_ON_CLOSE, self.confirm_close_ctrl.GetValue(),
        )

        # Library
        self.prefs.set(_p.KEY_LIBRARY_PATH, self.library_path_ctrl.GetValue().strip())
        self.prefs.set(_p.KEY_LIBRARY_ADULT_PATH, self.library_adult_path_ctrl.GetValue().strip())
        self.prefs.set(_p.KEY_LIBRARY_PATH_TEMPLATE, self.library_template_ctrl.GetValue())
        self.prefs.set(_p.KEY_LIBRARY_MISC_FOLDER, self.library_misc_ctrl.GetValue())
        self.prefs.set(
            _p.KEY_LIBRARY_ABANDONED_AFTER_DAYS,
            str(int(self.library_abandoned_ctrl.GetValue())),
        )

        # Downloads
        fmt_idx = self.format_ctrl.GetSelection()
        if fmt_idx >= 0:
            self.prefs.set(_p.KEY_FORMAT, _FORMAT_CHOICES[fmt_idx])
        html_style_idx = self.html_style_ctrl.GetSelection()
        if html_style_idx >= 0:
            self.prefs.set(_p.KEY_HTML_STYLE, _HTML_STYLE_VALUES[html_style_idx])
        chapter_notes_idx = self.chapter_notes_ctrl.GetSelection()
        if chapter_notes_idx >= 0:
            self.prefs.set(
                _p.KEY_CHAPTER_NOTES, _CHAPTER_NOTES_VALUES[chapter_notes_idx],
            )
        self.prefs.set_bool(_p.KEY_HR_AS_STARS, self.hr_stars_ctrl.GetValue())
        self.prefs.set_bool(
            _p.KEY_STRIP_NOTES, self.strip_notes_ctrl.GetValue(),
        )
        self.prefs.set_bool(_p.KEY_FICHUB, self.fichub_ctrl.GetValue())
        self.prefs.set_bool(_p.KEY_CF_SOLVE, self.cf_solve_ctrl.GetValue())
        self.prefs.set_bool(
            _p.KEY_MERGE_SERIES, self.merge_series_ctrl.GetValue(),
        )
        self.prefs.set(
            _p.KEY_WEBNOVEL_COOKIE,
            self.webnovel_cookie_ctrl.GetValue().strip(),
        )
        self.prefs.set(
            _p.KEY_AO3_COOKIE, self.ao3_cookie_ctrl.GetValue().strip(),
        )
        self.prefs.set(
            _p.KEY_AO3_USER_AGENT,
            self.ao3_user_agent_ctrl.GetValue().strip(),
        )
        self.prefs.set(
            _p.KEY_SCRIBBLEHUB_COOKIE,
            self.scribblehub_cookie_ctrl.GetValue().strip(),
        )
        self.prefs.set(
            _p.KEY_SUBSCRIBESTAR_COOKIE,
            self.subscribestar_cookie_ctrl.GetValue().strip(),
        )
        self.prefs.set(
            _p.KEY_STORIESONLINE_COOKIE,
            self.storiesonline_cookie_ctrl.GetValue().strip(),
        )

        # Audiobook
        self.prefs.set(
            _p.KEY_SPEECH_RATE, str(self.speech_rate_ctrl.GetValue()),
        )
        b_idx = self.attribution_ctrl.GetSelection()
        if 0 <= b_idx < len(self._attribution_choices):
            self.prefs.set(
                _p.KEY_ATTRIBUTION_BACKEND, self._attribution_choices[b_idx],
            )
        self.prefs.set(
            _p.KEY_ATTRIBUTION_MODEL_SIZE,
            self.attribution_size_ctrl.GetValue().strip(),
        )

        # Audiobookshelf
        self.prefs.set(_p.KEY_ABS_URL, self.abs_url_ctrl.GetValue().strip())
        self.prefs.set(_p.KEY_ABS_TOKEN, self.abs_token_ctrl.GetValue().strip())
        lib_idx = self.abs_library_ctrl.GetSelection()
        if 0 <= lib_idx < len(self._abs_library_ids):
            self.prefs.set(_p.KEY_ABS_LIBRARY_ID, self._abs_library_ids[lib_idx])
        fold_idx = self.abs_folder_ctrl.GetSelection()
        if 0 <= fold_idx < len(self._abs_folder_ids):
            self.prefs.set(_p.KEY_ABS_FOLDER_ID, self._abs_folder_ids[fold_idx])

        # Notifications
        self.prefs.set(
            _p.KEY_PUSHOVER_TOKEN, self.pushover_token_ctrl.GetValue().strip(),
        )
        self.prefs.set(
            _p.KEY_PUSHOVER_USER, self.pushover_user_ctrl.GetValue().strip(),
        )
        self.prefs.set(
            _p.KEY_DISCORD_WEBHOOK,
            self.discord_webhook_ctrl.GetValue().strip(),
        )
        self.prefs.set(
            _p.KEY_NOTIFY_EMAIL, self.notify_email_ctrl.GetValue().strip(),
        )

        # Watchlist
        self.prefs.set_bool(
            _p.KEY_WATCH_AUTOPOLL, self.watch_autopoll_ctrl.GetValue(),
        )
        w_idx = self.watch_interval_ctrl.GetSelection()
        if 0 <= w_idx < len(_WATCH_INTERVAL_PRESETS):
            self.prefs.set(
                _p.KEY_WATCH_POLL_INTERVAL_S,
                str(_WATCH_INTERVAL_PRESETS[w_idx][0]),
            )

        # Logging
        lvl_idx = self.log_level_ctrl.GetSelection()
        if lvl_idx >= 0:
            self.prefs.set(_p.KEY_LOG_LEVEL, _LOG_LEVELS[lvl_idx])
        self.prefs.set(_p.KEY_LOG_DIR, self.log_dir_ctrl.GetValue().strip())
        self.prefs.set_bool(
            _p.KEY_LOG_TO_FILE, self.log_to_file_ctrl.GetValue(),
        )

        if self.main_frame is not None:
            try:
                self.main_frame.apply_preferences()
            except Exception:
                logger.exception("main_frame.apply_preferences() failed")
