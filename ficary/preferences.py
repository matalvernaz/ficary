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
from . import translation
from .translation import _, N_, ngettext


logger = logging.getLogger(__name__)


_FORMAT_CHOICES = ["epub", "html", "txt", "audio"]

# Under the Library tab's path template.
_TEMPLATE_HINT = N_(
    "Placeholders: {fandom} {title} {author} {ext} {rating} {status}. "
    "Forward slashes separate path components."
)

# HTML title-page layouts for the "Default HTML layout" choice. Values
# mirror exporters.HTML_STYLES; the parallel labels are what the
# wx.Choice displays (index maps back to the value on save).
_HTML_STYLE_VALUES = ["modern", "classic"]
_HTML_STYLE_LABELS = [
    N_("Modern — heading and metadata table"),
    N_("Classic — plain legacy-downloader layout"),
]

# Per-chapter note blocks (AO3 Chapter Summary / Notes / End Notes).
# Values mirror exporters.CHAPTER_NOTES_MODES; same value/label scheme
# as the HTML-layout choice above.
_CHAPTER_NOTES_VALUES = ["keep", "collapse", "omit"]
_CHAPTER_NOTES_LABELS = [
    N_("Keep them in the chapter"),
    N_("Collapse them (HTML output only)"),
    N_("Leave them out entirely"),
]
_LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"]

# (seconds, display label) pairs for the watchlist poll-interval
# dropdown. All presets are >= watchlist.MIN_POLL_INTERVAL_S so the
# runtime clamp in WatchlistPoller never modifies what the dialog
# wrote — the 15-minute floor here is a UX choice (faster than
# 15 min is site-abusive for even modest watchlists), not the
# safety floor.
_WATCH_INTERVAL_PRESETS: list[tuple[int, str]] = [
    (15 * 60, N_("15 minutes")),
    (30 * 60, N_("30 minutes")),
    (60 * 60, N_("1 hour")),
    (2 * 60 * 60, N_("2 hours")),
    (4 * 60 * 60, N_("4 hours")),
    (8 * 60 * 60, N_("8 hours")),
    (12 * 60 * 60, N_("12 hours")),
    (24 * 60 * 60, N_("24 hours")),
]
_DEFAULT_WATCH_PRESET_INDEX = next(
    i for i, (secs, _label) in enumerate(_WATCH_INTERVAL_PRESETS)
    if secs == 60 * 60
)

# (seconds, display label) pairs for how often the check for new chapters
# asks about a story updated in the last 30 days: the values are
# launch_check.ACTIVE_RECHECK_CHOICES_S.
_ACTIVE_RECHECK_PRESETS: list[tuple[int, str]] = [
    (2 * 60 * 60, N_("2 hours")),
    (3 * 60 * 60, N_("3 hours")),
    (6 * 60 * 60, N_("6 hours")),
    (12 * 60 * 60, N_("12 hours")),
    (24 * 60 * 60, N_("24 hours")),
]


def _active_recheck_preset_index(saved) -> int:
    """Which of those choices to show for the saved setting: the one
    saved, or the default (6 hours) for anything else."""
    default = _p.DEFAULTS[_p.KEY_ACTIVE_STORY_RECHECK_S]
    try:
        seconds = int(saved)
    except (TypeError, ValueError):
        seconds = default
    for wanted in (seconds, default):
        for index, (secs, _label) in enumerate(_ACTIVE_RECHECK_PRESETS):
            if secs == wanted:
                return index
    return 0

_PUSHOVER_HELP = N_(
    "Pushover delivers watchlist alerts to your phone. Create an "
    "application at https://pushover.net/apps/build to get an API "
    "token; your user key is shown on your Pushover dashboard. Leave "
    "both blank to disable."
)
_DISCORD_HELP = N_(
    "Discord webhook URL — server channel settings → Integrations → "
    "Webhooks → New Webhook. Leave blank to disable."
)
_EMAIL_HELP = N_(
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


_KEPT_ON_RESTORE = frozenset({
    _p.KEY_LIBRARY_PATH,
    _p.KEY_LIBRARY_ADULT_PATH,
    _p.KEY_WEBNOVEL_COOKIE,
    _p.KEY_AO3_COOKIE,
    _p.KEY_AO3_USER_AGENT,
    _p.KEY_SCRIBBLEHUB_COOKIE,
    _p.KEY_SUBSCRIBESTAR_COOKIE,
    _p.KEY_STORIESONLINE_COOKIE,
    _p.KEY_ABS_URL,
    _p.KEY_ABS_TOKEN,
    _p.KEY_ABS_LIBRARY_ID,
    _p.KEY_ABS_FOLDER_ID,
    _p.KEY_PUSHOVER_TOKEN,
    _p.KEY_PUSHOVER_USER,
    _p.KEY_DISCORD_WEBHOOK,
    _p.KEY_NOTIFY_EMAIL,
})
"""What Restore All Preferences to Defaults leaves as it is: where the
stories are, and the sign-ins and addresses that took finding and
pasting in. They aren't ways of working someone might want undone, and
losing one means going back to a site for it. The AO3 browser name stays
with the AO3 cookie, which only works with the browser it came from."""


class _FreshInstallPrefs:
    """Preferences as a fresh install reads them, apart from the keys in
    ``kept``, which are read from ``prefs`` as they are.

    Answers the way :class:`ficary.prefs.Prefs` does when nothing is
    saved for a key: the default the caller asked with, or failing that
    the one in ``prefs.DEFAULTS``.
    """

    def __init__(self, prefs, kept: frozenset):
        self._prefs = prefs
        self._kept = kept

    def get(self, key, default=None):
        if key in self._kept:
            return self._prefs.get(key, default)
        if default is not None:
            return default
        return _p.DEFAULTS.get(key)

    def get_bool(self, key, default=None) -> bool:
        if key in self._kept:
            return self._prefs.get_bool(key, default)
        if default is not None:
            return bool(default)
        return bool(_p.DEFAULTS.get(key, False))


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


def _language_choices(saved: str) -> list[tuple[str, str]]:
    """The Language box's entries as (setting, what it says): the computer's language first, then by name every language with a file and English, each in its own name, so a person can find theirs whatever Ficary is showing. A saved language whose file has gone is kept, so OK doesn't change it."""
    computer_code = translation.resolve("")[0]
    choices = [(
        "",
        # Translators: the first entry of Preferences' Language box. {language} is the language it gives, in that language's own name ("Français").
        _("The computer's language ({language})").format(language=translation.language_name(computer_code)),
    )]
    codes = [translation.ENGLISH, *translation.available_languages()]
    named = []
    for code in codes:
        # Translators: an entry of Preferences' Language box: a language's own name and its code ("Français, fr"). Put the code first if that reads better in your language.
        named.append((code, _("{language}, {code}").format(language=translation.language_name(code), code=code)))
    if saved and saved not in codes:
        # Translators: an entry of Preferences' Language box, for the language chosen before when its file has since gone.
        named.append((saved, _("{language}, {code}: its file is missing").format(language=translation.language_name(saved), code=saved)))
    named.sort(key=lambda choice: choice[1].casefold())
    return choices + named


class PreferencesDialog(wx.Dialog):
    """Tabbed preferences dialog. Opens non-modally friendly (standard
    modal dialog with OK/Cancel). The owning MainFrame is responsible
    for syncing live UI controls after OK — see ``apply_to_main_frame``.
    """

    def __init__(self, parent, prefs, main_frame=None, *, page=None):
        """``page`` names a tab to open on ("library", for Library > Library Settings); the first tab otherwise."""
        super().__init__(
            parent, title=_("Preferences"),
            size=(640, 520),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.prefs = prefs
        self.main_frame = main_frame
        # The code of the language OK changed Ficary to, when it differs
        # from the one in use: the main window then offers a restart.
        self.new_language: str | None = None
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
        self.notebook.AddPage(self._build_general_tab(), _("General"))
        # What the Library window set until it went (2026-12-01).
        self._library_page_number = self.notebook.GetPageCount()
        self.notebook.AddPage(self._build_library_tab(), _("Library"))
        self.notebook.AddPage(self._build_downloads_tab(), _("Downloads"))
        self.notebook.AddPage(self._build_audiobook_tab(), _("Audiobook"))
        self.notebook.AddPage(self._build_audiobookshelf_tab(), _("Audiobookshelf"))
        self.notebook.AddPage(self._build_notifications_tab(), _("Notifications"))
        self.notebook.AddPage(self._build_watchlist_tab(), _("Watchlist"))
        self.notebook.AddPage(self._build_logging_tab(), _("Logging"))
        sizer.Add(self.notebook, 1, wx.EXPAND | wx.ALL, 8)

        btn_row = wx.StdDialogButtonSizer()
        ok_btn = wx.Button(panel, wx.ID_OK, _("&OK"))
        ok_btn.SetDefault()
        cancel_btn = wx.Button(panel, wx.ID_CANCEL, _("&Cancel"))
        btn_row.AddButton(ok_btn)
        btn_row.AddButton(cancel_btn)
        btn_row.Realize()

        # Under every tab, at the left of the row. Made after OK and
        # Cancel so Tab reaches it last. No access key: none is free on
        # every tab, and it is not one to press by accident.
        restore_btn = wx.Button(panel, label=_("Restore All Preferences to Defaults..."))
        restore_btn.SetName(_("Restore all preferences to defaults"))
        restore_btn.SetHelpText(_(
            "Put every setting on every tab back to how Ficary comes, after "
            "asking. Your library folders, site cookies, Audiobookshelf and "
            "notification details stay as they are. Nothing is saved until "
            "you press OK."
        ))
        restore_btn.Bind(wx.EVT_BUTTON, self._on_restore_all_defaults)
        bottom = wx.BoxSizer(wx.HORIZONTAL)
        bottom.Add(restore_btn, 0, wx.ALIGN_CENTER_VERTICAL)
        bottom.AddStretchSpacer()
        bottom.Add(btn_row, 0, wx.ALIGN_CENTER_VERTICAL)
        sizer.Add(bottom, 0, wx.EXPAND | wx.ALL, 8)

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

        # Alt+E: the other letters of "language" are the tabs' or this
        # page's.
        language_choices = _language_choices(self.prefs.get(_p.KEY_INTERFACE_LANGUAGE) or "")
        self._language_settings = [setting for setting, label in language_choices]
        row, self.language_ctrl = self._labeled_row(
            panel, _("Languag&e:"),
            lambda parent: wx.Choice(parent, choices=[label for setting, label in language_choices]),
        )
        self.language_ctrl.SetName(_("Language"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            # Translators: {folder} is where language files go on this computer.
            _("A new language shows from the next time Ficary starts. To add "
            "a language, put its file (fr.po for French) in {folder}").format(folder=translation.user_folder()),
        )

        self._add_help_text(
            sizer, panel,
            _("Downloads are saved to your library folder and sorted into "
            "fandom subfolders. Set it on the Library tab, along with the "
            "optional separate adult-library folder."),
        )

        # Filename template
        row, self.name_template_ctrl = self._labeled_row(
            panel, _("Default &filename template:"), wx.TextCtrl,
        )
        self.name_template_ctrl.SetName(_("Default filename template"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            _("Placeholders: {title}, {author}, {fandom}. Extension is "
            "appended automatically based on the chosen format."),
        )

        sizer.AddSpacer(8)

        self.check_updates_ctrl = wx.CheckBox(
            panel, label=_("Check for &updates automatically on launch"),
        )
        self.check_updates_ctrl.SetName(
            _("Check for updates automatically on launch")
        )
        sizer.Add(self.check_updates_ctrl, 0, wx.ALL, 6)

        # Alt+H: the other letters of "library" and "chapters" are taken
        # on this page or by the tabs.
        self.check_stories_ctrl = wx.CheckBox(
            panel, label=_("Check the library for new c&hapters while Ficary is open"),
        )
        self.check_stories_ctrl.SetName(
            _("Check the library for new chapters while Ficary is open")
        )
        self.check_stories_ctrl.SetToolTip(
            _("When Ficary opens, say what the last check found and how long "
            "ago that was. Then, while Ficary is open, ask each site now and "
            "then how many chapters your unfinished stories have, and say "
            "when any have new chapters. Nothing is downloaded; Library > "
            "Download New Chapters does that.")
        )
        sizer.Add(self.check_stories_ctrl, 0, wx.ALL, 6)

        # Alt+V: the other letters are taken on this page or by the tabs.
        recheck_labels = [_(label) for _secs, label in _ACTIVE_RECHECK_PRESETS]
        row, self.active_recheck_ctrl = self._labeled_row(
            panel, _("Check stories updated in the last 30 days e&very:"),
            lambda parent: wx.Choice(parent, choices=recheck_labels),
        )
        self.active_recheck_ctrl.SetName(_("Check stories updated in the last 30 days every"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            _("Quieter stories are checked less often: weekly if they updated "
            "in the last six months, monthly if in the last two years, and "
            "every 60 days if longer ago. Check All Stories for Updates "
            "checks every story at once."),
        )

        self.announce_ctrl = wx.CheckBox(
            panel, label=_("Have your screen &reader say when a download finishes"),
        )
        self.announce_ctrl.SetName(
            _("Have your screen reader say when a download finishes")
        )
        self.announce_ctrl.SetToolTip(
            _("Your screen reader says when a download, a library update or "
            "an audiobook finishes, and when the check at launch finds "
            "new chapters, wherever you are working. It also says what "
            "was done to a story from the library list: that its path was "
            "copied, that it was deleted. Only ever through a "
            "screen reader, never the computer's own voice.")
        )
        sizer.Add(self.announce_ctrl, 0, wx.ALL, 6)

        self.confirm_close_ctrl = wx.CheckBox(
            panel, label=_("&Warn before closing during an active download"),
        )
        self.confirm_close_ctrl.SetName(
            _("Warn before closing during an active download")
        )
        sizer.Add(self.confirm_close_ctrl, 0, wx.ALL, 6)

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_downloads_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        row, self.format_ctrl = self._labeled_row(
            panel, _("Default &format:"),
            lambda p: wx.Choice(p, choices=_FORMAT_CHOICES),
        )
        self.format_ctrl.SetName(_("Default format"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.html_style_ctrl = self._labeled_row(
            panel, _("Default &HTML layout:"),
            lambda p: wx.Choice(p, choices=[_(label) for label in _HTML_STYLE_LABELS]),
            help_text=(
                _("Applies to HTML output only. 'Classic' reproduces the "
                "plain title page and bare page title of legacy fanfic "
                "downloaders; chapter text is identical either way.")
            ),
        )
        self.html_style_ctrl.SetName(_("Default HTML layout"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.chapter_notes_ctrl = self._labeled_row(
            panel, _("AO3 chapter &notes (summaries, notes, end notes):"),
            lambda p: wx.Choice(p, choices=[_(label) for label in _CHAPTER_NOTES_LABELS]),
            help_text=(
                _("AO3 attaches structured note blocks to chapters — authors "
                "use them for warnings, glossaries, and footnotes, but also "
                "for chatter. 'Collapse' tucks each block behind a collapsed "
                "disclosure in HTML output (EPUB/TXT/audio keep them "
                "inline). 'Leave them out' removes them everywhere, "
                "including audiobook narration.")
            ),
        )
        self.chapter_notes_ctrl.SetName(_("AO3 chapter notes handling"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        sizer.AddSpacer(8)

        self.hr_stars_ctrl = wx.CheckBox(
            panel,
            label=(
                _("Mark scene &breaks clearly by default "
                "(* * * in text, a silence pause in audiobooks)")
            ),
        )
        self.hr_stars_ctrl.SetName(
            _("Mark scene breaks clearly by default — asterisks in text "
            "output, silence pause in audiobook output")
        )
        sizer.Add(self.hr_stars_ctrl, 0, wx.ALL, 6)

        self.strip_notes_ctrl = wx.CheckBox(
            panel, label=_("&Strip author's notes (A/N paragraphs) by default"),
        )
        self.strip_notes_ctrl.SetName(
            _("Strip author's notes by default")
        )
        sizer.Add(self.strip_notes_ctrl, 0, wx.ALL, 6)

        self.fichub_ctrl = wx.CheckBox(
            panel,
            label=_("Fast fanfiction.net &download via FicHub (may lag latest chapters)"),
        )
        self.fichub_ctrl.SetName(
            _("Fast fanfiction.net download via FicHub. Pulls the bulk of a "
            "fic in one request instead of the slow per-chapter crawl, then "
            "tops up any newer chapters. May lag the source by a few "
            "chapters; ignored for updates; falls back to a normal download "
            "if FicHub doesn't have the fic.")
        )
        sizer.Add(self.fichub_ctrl, 0, wx.ALL, 6)

        self.merge_series_ctrl = wx.CheckBox(
            panel,
            label=_("Co&mbine a series into one book (instead of one file per part)"),
        )
        self.merge_series_ctrl.SetName(
            _("Combine a series into one book instead of one file per part. "
            "Applies to AO3 and Literotica series URLs.")
        )
        sizer.Add(self.merge_series_ctrl, 0, wx.ALL, 6)

        self.cf_solve_ctrl = wx.CheckBox(
            panel,
            label=_("Use the Cloudflare so&lver when a download is blocked (opens a browser)"),
        )
        self.cf_solve_ctrl.SetName(
            _("When a site serves a Cloudflare challenge that blocks the "
            "download (such as AO3 'shields up'), open a real Chromium "
            "window to clear it, then reuse the result for 24 hours. "
            "First install it with the Optional Features button below "
            "('Cloudflare challenge solver'), then fully restart ficary.")
        )
        sizer.Add(self.cf_solve_ctrl, 0, wx.ALL, 6)

        feat_btn = wx.Button(panel, label=_("O&ptional Features..."))
        feat_btn.SetName(
            _("Optional Features — install the Cloudflare solver, EPUB, "
            "audiobook, and other add-ons")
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
            panel, _("Webno&vel.com cookie:"), _cookie,
            help_text=(
                _("Paste a logged-in browser Cookie header to download "
                "chapters you have unlocked; leave blank for free chapters "
                "only. Stored locally; coins are never spent.")
            ),
        )
        self.webnovel_cookie_ctrl.SetName(_("Webnovel.com cookie"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.ao3_cookie_ctrl = self._labeled_row(
            panel, _("&AO3 cookie:"), _cookie,
            help_text=(
                _("Paste a logged-in browser Cookie header to download "
                "restricted works and your private bookmarks / "
                "marked-for-later; leave blank for anonymous access. "
                "Stored locally.")
            ),
        )
        self.ao3_cookie_ctrl.SetName(_("AO3 cookie"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.ao3_user_agent_ctrl = self._labeled_row(
            panel, _("AO3 User-A&gent:"), _plain,
            help_text=(
                _("The browser User-Agent that goes with the AO3 cookie "
                "above. Only needed when AO3 has Cloudflare 'shields up' "
                "and blocks downloads: copy your browser's User-Agent and "
                "its cf_clearance cookie from the same session so the "
                "cookie validates. Leave blank otherwise.")
            ),
        )
        self.ao3_user_agent_ctrl.SetName(_("AO3 User-Agent"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.scribblehub_cookie_ctrl = self._labeled_row(
            panel, _("Scr&ibbleHub cookie:"), _cookie,
            help_text=(
                _("Paste a browser Cookie header to get past Cloudflare and, "
                "when logged in, download members-only and mature chapters; "
                "leave blank to rely on the Cloudflare solver. Stored "
                "locally.")
            ),
        )
        self.scribblehub_cookie_ctrl.SetName(_("ScribbleHub cookie"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.subscribestar_cookie_ctrl = self._labeled_row(
            panel, _("S&ubscribeStar cookie:"), _cookie,
            help_text=(
                _("Paste a logged-in browser Cookie header to download a "
                "creator's posts (the feed is subscriber-only, so this is "
                "required). Stored locally.")
            ),
        )
        self.subscribestar_cookie_ctrl.SetName(_("SubscribeStar cookie"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.storiesonline_cookie_ctrl = self._labeled_row(
            panel, _("S&toriesOnline cookie:"), _cookie,
            help_text=(
                _("Paste a Cookie header from a browser signed in to "
                "StoriesOnline (a free account is enough) to download whole "
                "stories; without it the site shows only the start of one. "
                "Stored locally.")
            ),
        )
        self.storiesonline_cookie_ctrl.SetName(_("StoriesOnline cookie"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        self._add_help_text(
            sizer, panel,
            _("These set the defaults that load on launch. Format, filename, "
            "and Save-to still live on the main window; FicHub, Combine "
            "series, and the site cookies moved here since they're set "
            "once and left alone."),
        )

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_audiobook_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        row, self.speech_rate_ctrl = self._labeled_row(
            panel, _("Default speech &rate (%):"),
            lambda p: wx.SpinCtrl(p, min=-50, max=100, initial=0, size=(90, -1)),
            help_text=(
                _("Integer percent delta applied to every TTS call. "
                "-20 is 20% slower, +30 is 30% faster.")
            ),
        )
        self.speech_rate_ctrl.SetName(_("Default speech rate percent"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            _("Integer percent delta applied to every TTS call. "
            "-20 is 20% slower, +30 is 30% faster."),
        )

        sizer.AddSpacer(8)

        self._attribution_choices = list(_attribution_module.available())
        display_labels = [
            _(_attribution_module.BACKENDS[b]["display"])
            for b in self._attribution_choices
        ]
        row, self.attribution_ctrl = self._labeled_row(
            panel, _("Default &attribution backend:"),
            lambda p: wx.Choice(p, choices=display_labels),
        )
        self.attribution_ctrl.SetName(_("Default attribution backend"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.attribution_size_ctrl = self._labeled_row(
            panel, _("Default model &size (BookNLP only):"), wx.TextCtrl,
        )
        self.attribution_size_ctrl.SetName(
            _("Default attribution model size (blank = default)")
        )
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            _("Leave blank to use the backend's default. BookNLP accepts "
            "'small' or 'big'; other backends ignore this field. "
            "When a backend isn't installed, audiobook renders fall "
            "back to the builtin attributor automatically."),
        )

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_audiobookshelf_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self._add_help_text(
            sizer, panel,
            _("Upload finished audiobooks (M4B) to an Audiobookshelf "
            "server. The token is a plain API key from your ABS user "
            "page — stored as-is, like the other credentials here. "
            "Fill in the server and token, then Fetch libraries to pick "
            "a target."),
        )

        row, self.abs_url_ctrl = self._labeled_row(
            panel, _("Server &URL:"), wx.TextCtrl,
        )
        self.abs_url_ctrl.SetName(_("Audiobookshelf server URL"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.abs_token_ctrl = self._labeled_row(
            panel, _("API &token:"),
            lambda p: wx.TextCtrl(p, style=wx.TE_PASSWORD),
        )
        self.abs_token_ctrl.SetName(_("Audiobookshelf API token"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        self.abs_fetch_btn = wx.Button(panel, label=_("&Fetch libraries"))
        self.abs_fetch_btn.SetName(_("Fetch Audiobookshelf libraries"))
        self.abs_fetch_btn.Bind(wx.EVT_BUTTON, self._on_abs_fetch_libraries)
        sizer.Add(self.abs_fetch_btn, 0, wx.ALL, 6)

        self._abs_library_ids: list[str] = []
        row, self.abs_library_ctrl = self._labeled_row(
            panel, _("&Library:"), lambda p: wx.Choice(p, choices=[]),
        )
        self.abs_library_ctrl.SetName(_("Audiobookshelf library"))
        self.abs_library_ctrl.Bind(wx.EVT_CHOICE, self._on_abs_library_pick)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        self._abs_folder_ids: list[str] = []
        row, self.abs_folder_ctrl = self._labeled_row(
            panel, _("Fol&der:"), lambda p: wx.Choice(p, choices=[]),
        )
        self.abs_folder_ctrl.SetName(_("Audiobookshelf folder"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        # Cache of the last fetch so a library pick can repopulate folders
        # without another network call.
        self._abs_libraries: list[dict] = []
        self.abs_status = wx.StaticText(panel, label="")
        self.abs_status.SetName(_("Audiobookshelf status"))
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
        self.abs_status.SetLabel(_("Contacting the server..."))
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
                _("Couldn't reach the server: {error}").format(error=exc),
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
        self.abs_library_ctrl.Set([lib["name"] for lib in libraries] or [_("(none)")])
        if libraries:
            self.abs_library_ctrl.SetSelection(0)
            self._on_abs_library_pick(None)
        count = len(libraries)
        self.abs_status.SetLabel(
            ngettext("Found {count} library.", "Found {count} libraries.", count).format(count=count)
        )

    def _on_abs_library_pick(self, event):
        idx = self.abs_library_ctrl.GetSelection()
        if not (0 <= idx < len(self._abs_libraries)):
            return
        folders = self._abs_libraries[idx].get("folders", [])
        self._abs_folder_ids = [f["id"] for f in folders]
        self.abs_folder_ctrl.Set(
            [f["fullPath"] or f["id"] for f in folders] or [_("(default)")]
        )
        if folders:
            self.abs_folder_ctrl.SetSelection(0)

    def _build_notifications_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self._add_help_text(
            sizer, panel,
            _("Credentials used by the watchlist to alert you about new "
            "chapters, new works from followed authors, and new "
            "matches for saved searches. Leave a channel blank to "
            "disable it."),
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
            panel, _("Pushover API &token:"), wx.TextCtrl,
            help_text=_(_PUSHOVER_HELP),
        )
        self.pushover_token_ctrl.SetName(_("Pushover API token"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.pushover_user_ctrl = self._labeled_row(
            panel, _("Pushover user &key:"), wx.TextCtrl,
            help_text=_(_PUSHOVER_HELP),
        )
        self.pushover_user_ctrl.SetName(_("Pushover user key"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(sizer, panel, _(_PUSHOVER_HELP))

        sizer.AddSpacer(8)
        row, self.discord_webhook_ctrl = self._labeled_row(
            panel, _("Discord &webhook URL:"), wx.TextCtrl,
            help_text=_(_DISCORD_HELP),
        )
        self.discord_webhook_ctrl.SetName(_("Discord webhook URL"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(sizer, panel, _(_DISCORD_HELP))

        sizer.AddSpacer(8)
        row, self.notify_email_ctrl = self._labeled_row(
            panel, _("Notification &email address:"), wx.TextCtrl,
            help_text=_(_EMAIL_HELP),
        )
        self.notify_email_ctrl.SetName(_("Notification email address"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(sizer, panel, _(_EMAIL_HELP))

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_library_tab(self):
        """The library's settings, which were the Library window's (Ctrl+L) until that window went (2026-12-01). Its jobs are on the Library menu; this tab is what Library > Library Settings opens."""
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self._add_help_text(
            sizer, panel,
            _("Where your stories are kept, and how their files are named "
            "and foldered. Import Existing Folder, Check All Stories for "
            "Updates, Reorganize Library and the rest are on the Library "
            "menu."),
        )

        # Each label is made before its box and the box before its button:
        # Windows names a box after the label made just before it.
        row, self.library_path_ctrl = self._labeled_row(
            panel, _("Library &folder:"), lambda p: wx.TextCtrl(p),
            help_text=(
                _("The main folder Ficary keeps your stories in. New "
                "downloads are filed into fandom subfolders here.")
            ),
        )
        self.library_path_ctrl.SetName(_("Library folder"))
        browse = wx.Button(panel, label=_("&Browse..."))
        browse.SetName(_("Browse for the library folder"))
        browse.SetHelpText(_("Pick the library folder with a folder chooser."))
        browse.Bind(
            wx.EVT_BUTTON,
            lambda event: self._choose_folder_into(self.library_path_ctrl, _("Choose library folder")),
        )
        row.Add(browse, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 6)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.library_adult_path_ctrl = self._labeled_row(
            panel, _("A&dult library folder (optional):"), lambda p: wx.TextCtrl(p),
            help_text=(
                _("Optional separate location for adult-only downloads "
                "(Literotica, AFF, etc.). When set, those stories are saved "
                "here instead of an Adult subfolder inside your main "
                "library, and the story list shows or hides them on their "
                "own. Leave blank to keep them under <library>/Adult.")
            ),
        )
        self.library_adult_path_ctrl.SetName(_("Adult library folder"))
        adult_browse = wx.Button(panel, label=_("Bro&wse..."))
        adult_browse.SetName(_("Browse for the adult library folder"))
        adult_browse.SetHelpText(_("Pick the separate adult-library folder with a folder chooser."))
        adult_browse.Bind(
            wx.EVT_BUTTON,
            lambda event: self._choose_folder_into(self.library_adult_path_ctrl, _("Choose separate adult-library folder")),
        )
        row.Add(adult_browse, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 6)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        row, self.library_template_ctrl = self._labeled_row(
            panel, _("Path &template:"), lambda p: wx.TextCtrl(p),
            help_text=(
                _("How files are named and foldered inside the library, using "
                "fields like {fandom}, {title}, {author}, and {ext}. Use "
                "Reset to restore the default.")
            ),
        )
        self.library_template_ctrl.SetName(_("Path template"))
        reset = wx.Button(panel, label=_("&Reset"))
        reset.SetName(_("Reset the path template"))
        reset.SetHelpText(_("Restore the default path template."))
        reset.Bind(wx.EVT_BUTTON, lambda event: self.library_template_ctrl.SetValue(_library_template.DEFAULT_TEMPLATE))
        row.Add(reset, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 6)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(sizer, panel, _(_TEMPLATE_HINT))

        row, self.library_misc_ctrl = self._labeled_row(
            panel, _("&Miscellaneous folder name:"), lambda p: wx.TextCtrl(p),
            help_text=(
                _("Folder name for stories whose fandom can't be determined, "
                "or crossovers that span several fandoms. Defaults to Misc.")
            ),
        )
        self.library_misc_ctrl.SetName(_("Miscellaneous folder name"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        # A whole number of days; 9999 (about 27 years) is past the point
        # where anyone would want a story checked.
        row, self.library_abandoned_ctrl = self._labeled_row(
            panel, _("Mark unfinished stories as &abandoned after (days; 0 = off):"),
            lambda p: wx.SpinCtrl(p, min=0, max=9999, initial=0),
            help_text=(
                _("An unfinished story that hasn't updated on its site in "
                "this many days goes on the abandoned list, and update checks "
                "skip it. Library > Check Abandoned Stories for Updates asks "
                "about the list when you choose to, and takes off it any story "
                "with new chapters. 730 (two years) unless you change it; set "
                "0 to turn this off. Library > Manage Abandoned Stories "
                "(Ctrl+Shift+A) lists them, and a story you revive there stays "
                "off the list.")
            ),
        )
        self.library_abandoned_ctrl.SetName(_("Mark unfinished stories as abandoned after, in days"))
        sizer.Add(row, 0, wx.ALL, 6)

        # The story list on the main window's Library tab. Both settings
        # are off unless turned on: the list then opens sorted by title,
        # with every filter on Any and adult stories hidden.
        self.remember_list_view_ctrl = wx.CheckBox(
            panel, label=_("Remember the story list's &sort and filters between sessions"),
        )
        self.remember_list_view_ctrl.SetName(_("Remember the story list's sort and filters between sessions"))
        self.remember_list_view_ctrl.SetHelpText(_(
            "When ticked, the story list opens with the sort and the Story "
            "status, Updated and Length filters it had when Ficary closed. "
            "When not, it opens sorted by title, showing every story."
        ))
        sizer.Add(self.remember_list_view_ctrl, 0, wx.ALL, 6)

        self.remember_show_adult_ctrl = wx.CheckBox(
            panel, label=_("Remember whether S&how adult is ticked between sessions"),
        )
        self.remember_show_adult_ctrl.SetName(_("Remember whether Show adult is ticked between sessions"))
        self.remember_show_adult_ctrl.SetHelpText(_(
            "When ticked, adult stories are shown or hidden at the start as "
            "they were when Ficary closed. When not, they start hidden "
            "every time."
        ))
        sizer.Add(self.remember_show_adult_ctrl, 0, wx.ALL, 6)

        reset_list_btn = wx.Button(panel, label=_("Reset Story &List Sort and Filters"))
        reset_list_btn.SetName(_("Reset story list sort and filters"))
        reset_list_btn.SetHelpText(_(
            "Put the story list back as it first comes, straight away: sorted "
            "by title, the search box empty, every filter on Any and adult "
            "stories hidden. Cancel doesn't undo it. Other settings are left "
            "alone."
        ))
        reset_list_btn.Bind(wx.EVT_BUTTON, self._on_reset_story_list)
        # Beside the button, so it is in view whenever the button is:
        # the tab scrolls, and a line under the button could be below
        # the bottom of the dialog. Says what the button did, for anyone
        # looking; the screen reader is told as well.
        self.reset_list_done = wx.StaticText(panel, label="")
        reset_row = wx.BoxSizer(wx.HORIZONTAL)
        reset_row.Add(reset_list_btn, 0, wx.ALIGN_CENTER_VERTICAL)
        reset_row.Add(self.reset_list_done, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 12)
        sizer.Add(reset_row, 0, wx.EXPAND | wx.ALL, 6)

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
            _("When enabled, ficary polls every watch on a schedule while "
            "the app is open and sends notifications for new chapters, "
            "new author works, and new search matches. Credentials come "
            "from the Notifications tab. Manage the list of watches "
            "from Watchlist → Manage watchlist (Ctrl+W)."),
        )

        self.watch_autopoll_ctrl = wx.CheckBox(
            panel,
            label=_("&Automatically poll the watchlist while ficary is open"),
        )
        self.watch_autopoll_ctrl.SetName(
            _("Automatically poll the watchlist in the background")
        )
        sizer.Add(self.watch_autopoll_ctrl, 0, wx.ALL, 6)

        interval_labels = [_(label) for _secs, label in _WATCH_INTERVAL_PRESETS]
        row, self.watch_interval_ctrl = self._labeled_row(
            panel, _("Poll &interval:"),
            lambda p: wx.Choice(p, choices=interval_labels),
        )
        self.watch_interval_ctrl.SetName(_("Poll interval"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            _("The interval is also capped internally at 5 minutes — "
            "faster polling risks tripping FFN's captcha on moderately "
            "sized watchlists."),
        )

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    def _build_logging_tab(self):
        panel = _ScrollingPage(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)

        row, self.log_level_ctrl = self._labeled_row(
            panel, _("&Log level:"),
            lambda p: wx.Choice(p, choices=_LOG_LEVELS),
        )
        self.log_level_ctrl.SetName(_("Log level"))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)

        self.log_to_file_ctrl = wx.CheckBox(
            panel, label=_("&Save log to file"),
        )
        self.log_to_file_ctrl.SetName(_("Save log to file"))
        sizer.Add(self.log_to_file_ctrl, 0, wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            _("Rotating file (1 MB × 3 backups). Use 'Open log folder' "
            "from the View menu to reveal it."),
        )

        log_dir_row = wx.BoxSizer(wx.HORIZONTAL)
        log_dir_row.Add(
            wx.StaticText(panel, label=_("Log &folder:")),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6,
        )
        self.log_dir_ctrl = wx.TextCtrl(panel)
        self.log_dir_ctrl.SetName(_("Log folder"))
        log_dir_row.Add(self.log_dir_ctrl, 1, wx.RIGHT, 4)
        log_browse_btn = wx.Button(panel, label=_("&Browse..."))
        log_browse_btn.Bind(wx.EVT_BUTTON, self._on_browse_log_dir)
        log_dir_row.Add(log_browse_btn, 0)
        sizer.Add(log_dir_row, 0, wx.EXPAND | wx.ALL, 6)
        self._add_help_text(
            sizer, panel,
            _("Where to write the log file. Leave blank for the default "
            "(<portable>/logs). Point it at a synced or shared folder to "
            "make logs easy to hand off. Applied when you click OK; a bad "
            "or unwritable path falls back to the default."),
        )

        panel.SetSizer(sizer)
        panel.setup_scrolling()
        return panel

    # ── Load / save ────────────────────────────────────────────

    def _load_values(self, source=None):
        """Populate every control from the current prefs snapshot, or from
        ``source`` when given (Restore All Preferences to Defaults gives
        the settings a fresh install has)."""
        prefs = self.prefs if source is None else source
        # Library
        self.library_path_ctrl.SetValue(prefs.get(_p.KEY_LIBRARY_PATH, "") or "")
        self.library_adult_path_ctrl.SetValue(prefs.get(_p.KEY_LIBRARY_ADULT_PATH, "") or "")
        self.library_template_ctrl.SetValue(
            prefs.get(_p.KEY_LIBRARY_PATH_TEMPLATE) or _library_template.DEFAULT_TEMPLATE
        )
        self.library_misc_ctrl.SetValue(
            prefs.get(_p.KEY_LIBRARY_MISC_FOLDER) or _library_template.DEFAULT_MISC_FOLDER
        )
        try:
            days = int(prefs.get(_p.KEY_LIBRARY_ABANDONED_AFTER_DAYS) or "0")
        except (TypeError, ValueError):
            days = 0
        self.library_abandoned_ctrl.SetValue(max(0, days))
        self.remember_list_view_ctrl.SetValue(
            prefs.get_bool(_p.KEY_LIBRARY_REMEMBER_LIST_VIEW)
        )
        self.remember_show_adult_ctrl.SetValue(
            prefs.get_bool(_p.KEY_LIBRARY_REMEMBER_SHOW_ADULT)
        )

        # General
        saved_language = prefs.get(_p.KEY_INTERFACE_LANGUAGE) or ""
        self.language_ctrl.SetSelection(
            self._language_settings.index(saved_language) if saved_language in self._language_settings else 0
        )
        self.name_template_ctrl.SetValue(
            prefs.get(_p.KEY_NAME_TEMPLATE) or ""
        )
        self.check_updates_ctrl.SetValue(
            prefs.get_bool(_p.KEY_CHECK_UPDATES)
        )
        self.check_stories_ctrl.SetValue(
            prefs.get_bool(_p.KEY_CHECK_STORIES_AT_LAUNCH)
        )
        self.active_recheck_ctrl.SetSelection(
            _active_recheck_preset_index(prefs.get(_p.KEY_ACTIVE_STORY_RECHECK_S))
        )
        self.announce_ctrl.SetValue(
            prefs.get_bool(_p.KEY_ANNOUNCE_FINISHED)
        )
        self.confirm_close_ctrl.SetValue(
            prefs.get_bool(_p.KEY_CONFIRM_CANCEL_ON_CLOSE)
        )

        # Downloads
        fmt = (prefs.get(_p.KEY_FORMAT) or "epub").lower()
        if fmt in _FORMAT_CHOICES:
            self.format_ctrl.SetSelection(_FORMAT_CHOICES.index(fmt))
        else:
            self.format_ctrl.SetSelection(0)
        html_style = (prefs.get(_p.KEY_HTML_STYLE) or "modern").lower()
        if html_style in _HTML_STYLE_VALUES:
            self.html_style_ctrl.SetSelection(_HTML_STYLE_VALUES.index(html_style))
        else:
            self.html_style_ctrl.SetSelection(0)
        chapter_notes = (prefs.get(_p.KEY_CHAPTER_NOTES) or "keep").lower()
        if chapter_notes in _CHAPTER_NOTES_VALUES:
            self.chapter_notes_ctrl.SetSelection(
                _CHAPTER_NOTES_VALUES.index(chapter_notes)
            )
        else:
            self.chapter_notes_ctrl.SetSelection(0)
        self.hr_stars_ctrl.SetValue(prefs.get_bool(_p.KEY_HR_AS_STARS))
        self.strip_notes_ctrl.SetValue(prefs.get_bool(_p.KEY_STRIP_NOTES))
        self.fichub_ctrl.SetValue(prefs.get_bool(_p.KEY_FICHUB))
        self.cf_solve_ctrl.SetValue(prefs.get_bool(_p.KEY_CF_SOLVE))
        self.merge_series_ctrl.SetValue(
            prefs.get_bool(_p.KEY_MERGE_SERIES))
        self.webnovel_cookie_ctrl.SetValue(
            prefs.get(_p.KEY_WEBNOVEL_COOKIE) or "")
        self.ao3_cookie_ctrl.SetValue(prefs.get(_p.KEY_AO3_COOKIE) or "")
        self.ao3_user_agent_ctrl.SetValue(
            prefs.get(_p.KEY_AO3_USER_AGENT) or "")
        self.scribblehub_cookie_ctrl.SetValue(
            prefs.get(_p.KEY_SCRIBBLEHUB_COOKIE) or "")
        self.subscribestar_cookie_ctrl.SetValue(
            prefs.get(_p.KEY_SUBSCRIBESTAR_COOKIE) or "")
        self.storiesonline_cookie_ctrl.SetValue(
            prefs.get(_p.KEY_STORIESONLINE_COOKIE) or "")

        # Audiobook
        try:
            rate = int(prefs.get(_p.KEY_SPEECH_RATE) or "0")
        except (TypeError, ValueError):
            rate = 0
        self.speech_rate_ctrl.SetValue(max(-50, min(100, rate)))

        backend = (prefs.get(_p.KEY_ATTRIBUTION_BACKEND) or "builtin")
        if backend in self._attribution_choices:
            self.attribution_ctrl.SetSelection(
                self._attribution_choices.index(backend)
            )
        else:
            self.attribution_ctrl.SetSelection(0)
        self.attribution_size_ctrl.SetValue(
            prefs.get(_p.KEY_ATTRIBUTION_MODEL_SIZE) or ""
        )

        # Audiobookshelf
        self.abs_url_ctrl.SetValue(prefs.get(_p.KEY_ABS_URL) or "")
        self.abs_token_ctrl.SetValue(prefs.get(_p.KEY_ABS_TOKEN) or "")
        saved_lib = prefs.get(_p.KEY_ABS_LIBRARY_ID) or ""
        saved_folder = prefs.get(_p.KEY_ABS_FOLDER_ID) or ""
        if saved_lib:
            self._abs_library_ids = [saved_lib]
            self.abs_library_ctrl.Set([_("(saved: {library})").format(library=saved_lib)])
            self.abs_library_ctrl.SetSelection(0)
        if saved_folder:
            self._abs_folder_ids = [saved_folder]
            self.abs_folder_ctrl.Set([_("(saved: {folder})").format(folder=saved_folder)])
            self.abs_folder_ctrl.SetSelection(0)

        # Notifications
        self.pushover_token_ctrl.SetValue(
            prefs.get(_p.KEY_PUSHOVER_TOKEN) or ""
        )
        self.pushover_user_ctrl.SetValue(
            prefs.get(_p.KEY_PUSHOVER_USER) or ""
        )
        self.discord_webhook_ctrl.SetValue(
            prefs.get(_p.KEY_DISCORD_WEBHOOK) or ""
        )
        self.notify_email_ctrl.SetValue(
            prefs.get(_p.KEY_NOTIFY_EMAIL) or ""
        )

        # Watchlist
        self.watch_autopoll_ctrl.SetValue(
            prefs.get_bool(_p.KEY_WATCH_AUTOPOLL)
        )
        try:
            current_interval = int(
                prefs.get(_p.KEY_WATCH_POLL_INTERVAL_S)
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
        level = (prefs.get(_p.KEY_LOG_LEVEL) or "INFO").upper()
        if level in _LOG_LEVELS:
            self.log_level_ctrl.SetSelection(_LOG_LEVELS.index(level))
        else:
            self.log_level_ctrl.SetSelection(_LOG_LEVELS.index("INFO"))
        self.log_dir_ctrl.SetValue(prefs.get(_p.KEY_LOG_DIR) or "")
        self.log_to_file_ctrl.SetValue(
            prefs.get_bool(_p.KEY_LOG_TO_FILE)
        )

    def _on_browse_log_dir(self, event):
        dlg = wx.DirDialog(
            self, _("Choose log folder"),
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

    def _on_reset_story_list(self, event):
        """Put the main window's story list back as it first comes, now,
        and say so on the tab and through the screen reader."""
        panel = getattr(self.main_frame, "library_panel", None)
        if panel is not None:
            panel.reset_view()
        else:
            # No main window (a test, or Preferences opened on its own):
            # what the next start reads is all there is to reset.
            from .library.browser import ListView
            self.prefs.set(_p.KEY_LIBRARY_LIST_VIEW, ListView().to_json())
            self.prefs.set_bool(_p.KEY_LIBRARY_LIST_SHOW_ADULT, False)
        done = _("Done. The story list is sorted by title and shows every story, adult ones hidden.")
        # Wrapped to the room left of the tab beside the button, which
        # depends on how wide the system draws the button's text.
        page = self.reset_list_done.GetParent()
        room = page.GetClientSize().width - self.reset_list_done.GetPosition().x - self.FromDIP(12)
        self.reset_list_done.SetLabel(done)
        self.reset_list_done.Wrap(max(room, self.FromDIP(150)))
        page.Layout()
        page.FitInside()
        from .announce import announce
        announce(done)

    def _on_restore_all_defaults(self, event):
        """Ask, then fill every box on every tab with what a fresh install
        has, apart from the folders, sign-ins and addresses in
        ``_KEPT_ON_RESTORE``. OK saves it like any other change; Cancel
        leaves every setting as it was."""
        answer = wx.MessageBox(
            _("Put every setting in Preferences back to how Ficary comes?\n\n"
            "Your library folders, site cookies, and Audiobookshelf and "
            "notification details stay as they are.\n\n"
            "Nothing is saved until you press OK. Cancel keeps your settings "
            "as they were."),
            _("Restore All Preferences to Defaults"),
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
            self,
        )
        if answer != wx.YES:
            return
        self._load_values(_FreshInstallPrefs(self.prefs, _KEPT_ON_RESTORE))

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
        language_index = self.language_ctrl.GetSelection()
        if language_index >= 0:
            saved_language = self.prefs.get(_p.KEY_INTERFACE_LANGUAGE) or ""
            chosen_language = self._language_settings[language_index]
            self.prefs.set(_p.KEY_INTERFACE_LANGUAGE, chosen_language)
            if chosen_language != saved_language:
                code = translation.resolve(chosen_language)[0]
                if code != translation.current_language():
                    self.new_language = code
        self.prefs.set(_p.KEY_NAME_TEMPLATE, self.name_template_ctrl.GetValue())
        self.prefs.set_bool(
            _p.KEY_CHECK_UPDATES, self.check_updates_ctrl.GetValue(),
        )
        self.prefs.set_bool(
            _p.KEY_CHECK_STORIES_AT_LAUNCH, self.check_stories_ctrl.GetValue(),
        )
        recheck_index = self.active_recheck_ctrl.GetSelection()
        if 0 <= recheck_index < len(_ACTIVE_RECHECK_PRESETS):
            self.prefs.set(
                _p.KEY_ACTIVE_STORY_RECHECK_S,
                str(_ACTIVE_RECHECK_PRESETS[recheck_index][0]),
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
        self.prefs.set_bool(
            _p.KEY_LIBRARY_REMEMBER_LIST_VIEW, self.remember_list_view_ctrl.GetValue(),
        )
        self.prefs.set_bool(
            _p.KEY_LIBRARY_REMEMBER_SHOW_ADULT, self.remember_show_adult_ctrl.GetValue(),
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
