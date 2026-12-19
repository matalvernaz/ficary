"""Persistent GUI preferences.

Frozen Windows builds store preferences as ``settings.ini`` next to
ficary.exe (portable — no registry dependency, moves with the folder).
Non-frozen installs use ``wx.Config`` with its platform default
(dotfile on POSIX, registry on Windows) so pip-installed ficary
behaves the same as it always has. Either way the accessor methods
below stay identical.
"""

import logging
import os
import re as _re
import threading
import time
import uuid
from pathlib import Path

from . import portable

logger = logging.getLogger(__name__)


def llm_provider_pref_keys(provider: str) -> tuple[str, str, str]:
    """Compute the per-provider ``(model, api_key, endpoint)`` pref
    keys used by the LLM settings dialog to keep each provider's
    credentials separate.

    The active provider's values are still mirrored into the legacy
    ``llm_model`` / ``llm_api_key`` / ``llm_endpoint`` keys that the
    rest of the app reads — these per-provider keys are an *archive*
    so a user with both an OpenAI and an Anthropic key doesn't lose
    one when switching the dropdown.

    Provider names are slugified (``openai-compatible`` →
    ``openai_compatible``) so wx.Config sees stable, separator-free
    key names regardless of how the provider id is spelled. Pure
    function on a string so it's testable without wx.
    """
    slug = _re.sub(r"[^a-z0-9]+", "_", provider.lower()).strip("_")
    if not slug:
        slug = "default"
    return (
        f"llm_{slug}_model",
        f"llm_{slug}_api_key",
        f"llm_{slug}_endpoint",
    )

KEY_NAME_TEMPLATE = "name_template"
KEY_FORMAT = "format"
# Legacy. The library root is the download destination; a Save-to folder
# outside it is a per-download override that deliberately does not
# persist. Read only by _migrate_output_dir_to_library, which promotes a
# pre-2.19 value into KEY_LIBRARY_PATH and then deletes it.
KEY_OUTPUT_DIR = "output_dir"
KEY_CHECK_UPDATES = "check_updates"
# Check the library for new chapters while the main window is open: the
# stored answer as it opens, then rounds in the background
# (ficary/library/background_check.py). Only chapter counts are asked
# for, only for stories that are due, and nothing is downloaded. On by
# default. The name is from when it ran only at launch.
KEY_CHECK_STORIES_AT_LAUNCH = "check_stories_at_launch"
# How often, in seconds, that check asks about a story updated in the
# last 30 days (launch_check.ACTIVE_RECHECK_CHOICES_S); quieter stories
# are asked less often.
KEY_ACTIVE_STORY_RECHECK_S = "active_story_recheck_s"
# Have the screen reader say when a download, library update or
# audiobook finishes (ficary.announce). Only ever through a screen
# reader. On by default.
KEY_ANNOUNCE_FINISHED = "announce_finished"
KEY_SKIPPED_VERSION = "skipped_update_version"
# Unix timestamp (seconds) until which the update prompt is suppressed
# even when a new version is available. Set when the user clicks
# "Remind Me Later" — without it, the prompt re-fires at every
# launch, which trains users into reflex-skipping releases.
KEY_UPDATE_SNOOZED_UNTIL = "update_snoozed_until"

# How long "Remind Me Later" silences the update prompt for. One day:
# it was three, and the check only ran at launch, so someone who
# pressed it and kept Ficary open was never asked again and forgot
# the update was there.
UPDATE_SNOOZE_S = 24 * 60 * 60
# How often a Ficary that stays open asks GitHub again for a new
# version, so that a release, or a snooze running out, reaches someone
# who never restarts it. While the prompt is snoozed nothing is asked.
UPDATE_RECHECK_S = 60 * 60
KEY_HR_AS_STARS = "hr_as_stars"
KEY_STRIP_NOTES = "strip_notes"
# HTML title-page layout: "modern" (styled heading + metadata table)
# or "classic" (flat legacy-downloader paragraph list). Mirrors
# exporters.HTML_STYLE_MODERN / HTML_STYLE_CLASSIC; kept as a literal so
# this lightweight module needn't import the heavy exporters package.
KEY_HTML_STYLE = "html_style"
# Structured per-chapter note blocks (AO3's Chapter Summary / Notes /
# End Notes): "keep" inline, "collapse" behind a <details> disclosure
# (HTML export only; others read it as keep), or "omit" entirely.
# Mirrors exporters.CHAPTER_NOTES_MODES; literal for the same reason.
KEY_CHAPTER_NOTES = "chapter_notes"
# Pair with KEY_STRIP_NOTES: when on, ``strip_an_via_llm`` runs after
# the regex pass to catch author's notes that the heuristic missed.
# Off by default; the LLM round-trip costs latency (and tokens on
# paid providers).
KEY_LLM_STRIP_NOTES = "llm_strip_notes"
# FFN-only: prefer FicHub's shared cache over a direct chapter-by-chapter
# scrape. Off by default — FicHub's copy can lag the latest chapters, so
# it's opt-in and ignored for updates. See ficary/fichub.py.
KEY_FICHUB = "fichub"
# Combine a downloaded series (AO3 /series/, Literotica /series/se/) into a
# single file with every part as a chapter, instead of one file per part.
# Off by default so upgrading doesn't silently change the per-part behavior
# existing users get when they paste a series URL.
KEY_MERGE_SERIES = "merge_series"
# webnovel.com logged-in session cookie (a raw "Cookie:" header string).
# Optional — lets the user pull chapters their account has unlocked.
# Plain-text in the config file, same as the LLM/Pushover/Discord secrets.
KEY_WEBNOVEL_COOKIE = "webnovel_cookie"
# AO3 logged-in session cookie (raw "Cookie:" header). Optional — unlocks
# restricted works and private bookmarks. Plain-text, same as the others.
KEY_AO3_COOKIE = "ao3_cookie"
# Browser User-Agent to pin alongside KEY_AO3_COOKIE. Cloudflare binds a
# cf_clearance cookie to the UA that solved the challenge, so a pasted
# clearance cookie only validates when this matches. Optional.
KEY_AO3_USER_AGENT = "ao3_user_agent"
# Enable the Playwright Cloudflare solver (--cf-solve) for downloads
# started from the GUI. Off by default — it needs the cf-solve optional
# feature installed and opens a browser window on a blocked download.
KEY_CF_SOLVE = "cf_solve"
# ScribbleHub cookie (raw "Cookie:" header). Optional — carries the
# Cloudflare clearance cookie so fetches get past the challenge, and
# unlocks members-only / mature chapters when logged in.
KEY_SCRIBBLEHUB_COOKIE = "scribblehub_cookie"
# SubscribeStar cookie (raw "Cookie:" header). Required for any download —
# the creator feed is subscriber-only.
KEY_SUBSCRIBESTAR_COOKIE = "subscribestar_cookie"
# StoriesOnline cookie (raw "Cookie:" header) from a signed-in browser:
# without one SOL shows only the start of a story.
KEY_STORIESONLINE_COOKIE = "storiesonline_cookie"
KEY_SPEECH_RATE = "speech_rate"
KEY_ATTRIBUTION_BACKEND = "attribution_backend"
KEY_ATTRIBUTION_MODEL_SIZE = "attribution_model_size"
# LLM attribution settings — only consulted when
# KEY_ATTRIBUTION_BACKEND == "llm". Provider is one of
# "ollama", "openai", "anthropic", "claude-code", "openai-compatible"
# (attribution.LLM_PROVIDERS). For "claude-code" there is no key, and
# the endpoint is where the claude program is.
# api_key is plain-text in the config file (the same store already
# holds Pushover/Discord secrets); endpoint blank means the provider's
# default (Ollama: localhost:11434, OpenAI: api.openai.com/v1, ...).
KEY_LLM_PROVIDER = "llm_provider"
KEY_LLM_MODEL = "llm_model"
KEY_LLM_API_KEY = "llm_api_key"
KEY_LLM_ENDPOINT = "llm_endpoint"
# Per-request timeout for LLM calls, in seconds. Sized for the slow end
# of self-hosted setups: a 14B model on CPU (or partial GPU offload)
# can spend 5+ minutes on a long chapter. 0 means "use the env var
# FICARY_LLM_TIMEOUT_S, then the built-in 300s default" — anyone who
# explicitly sets this in the GUI gets the value they typed regardless
# of the env. Bound is enforced in the dialog (60-3600).
KEY_LLM_REQUEST_TIMEOUT_S = "llm_request_timeout_s"
# Comma-separated list of enabled TTS provider names. Empty == fall
# back to "all installed providers" so a fresh install (just edge-tts)
# behaves like 2.1.x. The audiobook generator pulls the union of every
# listed provider's voice catalog into the per-character pool.
KEY_TTS_PROVIDERS = "tts_providers"
KEY_LOG_LEVEL = "log_level"
KEY_LOG_TO_FILE = "log_to_file"
# Custom folder for the log file. Blank = the default <portable>/logs.
# Lets the user point logs at a synced/shared folder for easy hand-off.
KEY_LOG_DIR = "log_dir"
# Prompt before closing the main window while a long-running job
# (download, audiobook build, search, etc.) is still active. The
# prompt's "Don't ask again" checkbox flips this pref off.
KEY_CONFIRM_CANCEL_ON_CLOSE = "confirm_cancel_on_close"
# The language of Ficary's windows (ficary/translation.py): "" for the
# computer's, "en" for English, or a language file's code ("fr", "pt_BR").
# Read when the main window is built, so a change shows from the next start.
KEY_INTERFACE_LANGUAGE = "interface_language"
KEY_STORY_PICKER_SORT = "story_picker_sort"
# Library manager — auto-sort downloads into category subdirs and
# re-check existing files (including foreign ones from FanFicFare /
# FicHub) for updates.
KEY_LIBRARY_PATH = "library_path"
KEY_LIBRARY_PATH_TEMPLATE = "library_path_template"
KEY_LIBRARY_INDEX_PATH = "library_index_path"  # blank → program config dir
KEY_LIBRARY_MISC_FOLDER = "library_misc_folder"
# Folder name for original-fiction downloads (Royal Road). Distinct
# from the misc bucket because "no fandom on an original-fiction
# site" means "the work IS original", not "we couldn't classify".
KEY_LIBRARY_ORIGINAL_FOLDER = "library_original_folder"
# Folder name for adult-only / erotica downloads. Same reasoning as
# the original-fiction folder: a visible separate subtree keeps
# adult content out of the general fandom listing.
KEY_LIBRARY_ADULT_FOLDER = "library_adult_folder"
# Optional SEPARATE root path for adult-only / erotica downloads. When
# set, adult-adapter stories are written here — a wholly different
# location (e.g. an unsynced or encrypted folder) — instead of the
# <library>/<adult_folder> subtree. Blank (default) keeps the subfolder
# behaviour. The library index tracks it as its own root, so the browser
# lists and hides it independently of the main library.
KEY_LIBRARY_ADULT_PATH = "library_adult_path"
# Mark unfinished stories abandoned once they have not updated on their
# site for this many days, so update checks skip them (abandoned.py's
# sweep, run by every check for new chapters, library update and scan).
# Non-positive turns it off. Two years by default since 2026-12-17; it
# was off by default while the sweep went by the file's modified time.
KEY_LIBRARY_ABANDONED_AFTER_DAYS = "library_abandoned_after_days"
KEY_LIBRARY_AMBIGUOUS_PROMPT = "library_ambiguous_prompt"
KEY_LIBRARY_REORGANIZE_CONFIRM_EACH = "library_reorganize_confirm_each"
# Whether the story list on the Library tab starts with the sort and the
# Story status, Updated and Length filters it had when Ficary closed.
# Off unless turned on in Preferences, so a filter left on can't make
# stories look missing to someone who never asked for it.
KEY_LIBRARY_REMEMBER_LIST_VIEW = "library_remember_list_view"
# The story list's sort and filters, as JSON (see library/browser.py's
# ListView), written while remembering is on.
KEY_LIBRARY_LIST_VIEW = "library_list_view"
# Whether the story list starts with Show adult as it was left. A setting
# of its own, off unless turned on: adult stories start hidden.
KEY_LIBRARY_REMEMBER_SHOW_ADULT = "library_remember_show_adult"
# The Show adult tick as it was left, written while that is remembered.
KEY_LIBRARY_LIST_SHOW_ADULT = "library_list_show_adult"
# Has the GUI already offered the user the one-time "your scanned
# library is the obvious default download folder, want to use it?"
# prompt. Flipped to True on the first answer (yes or no); we never
# re-ask so users who opt out aren't nagged on every launch.
KEY_LIBRARY_DEFAULT_PROMPTED = "library_default_prompted"
# Has the GUI asked, the first time it opened, where the library folder
# should be. Set on the first ask whatever the answer, so it is asked
# once; Cancel leaves the question to the first download, as before.
KEY_LIBRARY_ASKED_AT_START = "library_asked_at_start"
# Per-tab JSON blobs: {"query": "...", "filters": {key: value, ...}}
KEY_SEARCH_STATE_FFN = "search_state_ffn"
KEY_SEARCH_STATE_AO3 = "search_state_ao3"
KEY_SEARCH_STATE_ROYALROAD = "search_state_royalroad"
KEY_SEARCH_STATE_LITEROTICA = "search_state_literotica"
KEY_SEARCH_STATE_WATTPAD = "search_state_wattpad"
# Watchlist notification channels — see ficary.notifications for semantics.
# Pushover creds are a per-user + per-application pair; Discord is a single
# webhook URL; email uses the same SMTP config as --send-to-kindle and only
# needs the recipient address stored here.
KEY_PUSHOVER_TOKEN = "pushover_token"
KEY_PUSHOVER_USER = "pushover_user"
KEY_DISCORD_WEBHOOK = "discord_webhook"
KEY_NOTIFY_EMAIL = "notify_email"
# Watchlist background polling — GUI only; the CLI uses `--watch-run` on
# demand. `KEY_WATCH_POLL_INTERVAL_S` is clamped at load time to the
# floor defined in watchlist.MIN_POLL_INTERVAL_S so a corrupt config
# can't make the app hammer sites.
KEY_WATCH_AUTOPOLL = "watch_autopoll"
KEY_WATCH_POLL_INTERVAL_S = "watch_poll_interval_s"

# Audiobookshelf upload target for finished M4Bs (parallel to
# --send-to-kindle). The token is a plain API key from the ABS user
# page, stored as-is — same posture as the Pushover/SMTP/cookie
# secrets above.
KEY_ABS_URL = "abs_url"
KEY_ABS_TOKEN = "abs_token"
KEY_ABS_LIBRARY_ID = "abs_library_id"
KEY_ABS_FOLDER_ID = "abs_folder_id"
KEY_ABS_AUTO_SEND = "abs_auto_send"

# In-app reader. Font size + theme apply to the chapter text control;
# tts_mode is "screenreader" (let the user's screen reader read the text) or
# "appvoice" (the app speaks via edge/piper — Phase 2). autoadvance moves to
# the next chapter when app-voice reaches the end of one.
KEY_READER_FONT_PT = "reader_font_pt"
KEY_READER_THEME = "reader_theme"
KEY_READER_TTS_MODE = "reader_tts_mode"
KEY_READER_AUTOADVANCE = "reader_autoadvance"
KEY_READER_VOICE = "reader_voice"
KEY_READER_LANGUAGE = "reader_language"

# Find (the reader's now; the library's and the command line's to come): the options last chosen, which way F3 goes (up, else down) and whether it wraps round past the ends of a story, and the last ten things searched for, as a JSON list, newest first (ficary/find_settings.py).
KEY_FIND_MATCH_CASE = "find_match_case"
KEY_FIND_WHOLE_WORD = "find_whole_word"
KEY_FIND_REGULAR_EXPRESSION = "find_regular_expression"
KEY_FIND_UP = "find_up"
KEY_FIND_WRAP = "find_wrap"
KEY_FIND_HISTORY = "find_history"

# Default GUI polling interval for the watchlist background thread, in
# seconds. One hour balances freshness against site politeness — FFN's
# 6s/request floor means even a 50-watch list fits comfortably inside
# an hour, and every other supported site is faster.
DEFAULT_WATCH_POLL_INTERVAL_S = 60 * 60

DEFAULTS = {
    KEY_NAME_TEMPLATE: "{title} - {author}",
    KEY_FORMAT: "epub",
    KEY_CHECK_UPDATES: True,
    KEY_CHECK_STORIES_AT_LAUNCH: True,
    KEY_ACTIVE_STORY_RECHECK_S: 6 * 60 * 60,
    KEY_ANNOUNCE_FINISHED: True,
    KEY_HR_AS_STARS: False,
    KEY_STRIP_NOTES: False,
    KEY_HTML_STYLE: "modern",  # exporters.HTML_STYLE_MODERN
    KEY_CHAPTER_NOTES: "keep",  # exporters.CHAPTER_NOTES_KEEP
    KEY_LLM_STRIP_NOTES: False,
    KEY_FICHUB: False,
    KEY_MERGE_SERIES: False,
    KEY_WEBNOVEL_COOKIE: "",
    KEY_AO3_COOKIE: "",
    KEY_SCRIBBLEHUB_COOKIE: "",
    KEY_SUBSCRIBESTAR_COOKIE: "",
    KEY_STORIESONLINE_COOKIE: "",
    KEY_SPEECH_RATE: "0",
    KEY_ATTRIBUTION_BACKEND: "builtin",
    KEY_ATTRIBUTION_MODEL_SIZE: "",
    KEY_LLM_PROVIDER: "ollama",
    KEY_LLM_MODEL: "llama3.1:8b",
    KEY_LLM_API_KEY: "",
    KEY_LLM_ENDPOINT: "",
    KEY_LLM_REQUEST_TIMEOUT_S: 0,
    KEY_TTS_PROVIDERS: "",
    KEY_LOG_LEVEL: "INFO",
    KEY_LOG_TO_FILE: False,
    KEY_LOG_DIR: "",
    KEY_CONFIRM_CANCEL_ON_CLOSE: True,
    KEY_INTERFACE_LANGUAGE: "",
    KEY_LIBRARY_PATH_TEMPLATE: "{fandom}/{title} - {author}.{ext}",
    KEY_LIBRARY_MISC_FOLDER: "Misc",
    # Two years. It was 0 (off) while the sweep went by the file's
    # modified time, which got it wrong both ways.
    KEY_LIBRARY_ABANDONED_AFTER_DAYS: "730",
    KEY_LIBRARY_AMBIGUOUS_PROMPT: True,
    KEY_LIBRARY_REORGANIZE_CONFIRM_EACH: True,
    KEY_LIBRARY_REMEMBER_LIST_VIEW: False,
    KEY_LIBRARY_LIST_VIEW: "",
    KEY_LIBRARY_REMEMBER_SHOW_ADULT: False,
    KEY_LIBRARY_LIST_SHOW_ADULT: False,
    KEY_WATCH_AUTOPOLL: False,
    KEY_WATCH_POLL_INTERVAL_S: DEFAULT_WATCH_POLL_INTERVAL_S,
    KEY_READER_FONT_PT: 14,
    KEY_READER_THEME: "light",
    KEY_READER_TTS_MODE: "screenreader",
    KEY_READER_AUTOADVANCE: True,
    KEY_READER_VOICE: "",
    KEY_READER_LANGUAGE: "",
    KEY_FIND_MATCH_CASE: False,
    KEY_FIND_WHOLE_WORD: False,
    KEY_FIND_REGULAR_EXPRESSION: False,
    KEY_FIND_UP: False,
    KEY_FIND_WRAP: True,
    KEY_FIND_HISTORY: "",
    KEY_ABS_URL: "",
    KEY_ABS_TOKEN: "",
    KEY_ABS_LIBRARY_ID: "",
    KEY_ABS_FOLDER_ID: "",
    KEY_ABS_AUTO_SEND: False,
}


def _native_config_collides(wx) -> bool:
    """Would wx's native per-user config file be our data *directory*?

    On Linux ``wx.FileConfig.GetLocalFileName("ficary")`` is
    ``~/.ficary`` — the same path :mod:`ficary.portable` uses for the
    data directory. wx then tries to write a file over a directory,
    every ``Flush`` fails with "Is a directory", and settings looked
    saved until the next launch. Where the native location is a real
    file (Windows registry, macOS preferences) it is left alone.
    """
    if wx.GetApp() is None:
        # Without a running app wx cannot resolve the standard paths,
        # and constructing a FileConfig raises. Leave the decision to
        # the caller's fallback.
        return False
    try:
        native = Path(wx.FileConfig.GetLocalFileName("ficary"))
    except Exception:
        return False
    if native.is_dir():
        return True
    try:
        return native.resolve() == portable.portable_root().resolve()
    except OSError:
        return False


def _migrate_native_wx_config(cfg) -> None:
    """Copy anything readable from the native store into our own file.

    Only fires into an empty store. On the platform this exists for the
    native store never persisted anything, so this is usually a no-op —
    but a user whose native path *did* work before must not lose their
    settings when the file moves.
    """
    try:
        import wx

        if cfg.GetNumberOfEntries() > 0:
            return
        native = wx.Config("ficary")
        more, key, index = native.GetFirstEntry()
        copied = 0
        while more:
            cfg.Write(key, native.Read(key, ""))
            copied += 1
            more, key, index = native.GetNextEntry(index)
        if copied:
            cfg.Flush()
            logger.info(
                "Migrated %d preference(s) from the native store to %s",
                copied, portable.settings_file(),
            )
    except Exception:
        logger.debug("native preference migration failed", exc_info=True)


def _migrate_legacy_wx_config(cfg) -> None:
    """First run under the new name: copy prefs from the pre-rename
    ``wx.Config("ffn-dl")`` store so pip/dev users keep their settings.
    Only fires into an empty new store; best-effort."""
    try:
        import wx
        if cfg.GetNumberOfEntries() > 0:
            return
        old = wx.Config("ffn-dl")
        more, key, index = old.GetFirstEntry()
        copied = 0
        while more:
            cfg.Write(key, old.Read(key, ""))
            copied += 1
            more, key, index = old.GetNextEntry(index)
        if copied:
            cfg.Flush()
    except Exception:
        pass


def _migrate_output_dir_to_library(cfg) -> None:
    """Promote a pre-2.19 ``output_dir`` into ``library_path``, then drop it.

    ``output_dir`` used to be a persistent "Default output folder" pref
    that duplicated the library root. The two could drift, and when the
    saved value fell outside the library root ``_resolve_output_dir``
    took its staging-directory early return and downloads stopped being
    sorted into the library at all.

    Only fires when no library is configured: someone who set up a
    library has already stated where stories live, and their stale
    ``output_dir`` must not override it. Best-effort; deleting the key
    is optional since nothing reads it any more."""
    try:
        library = cfg.Read(KEY_LIBRARY_PATH, "")
        legacy = cfg.Read(KEY_OUTPUT_DIR, "")
        if legacy and not library:
            cfg.Write(KEY_LIBRARY_PATH, legacy)
        if legacy:
            cfg.DeleteEntry(KEY_OUTPUT_DIR)
            cfg.Flush()
    except Exception:
        pass


class _FileStore:
    """A wx-free reader/writer for ``settings.ini``.

    ``wx.Config`` needs a running ``wx.App``, which a command-line run
    does not have, so ``ficary <url>`` used to read no preferences at
    all: the library folder, download format, cookies and auto-sort
    settings the user had configured in the app were all invisible to
    it. The GUI's own store is a flat ``key=value`` file, so reading it
    directly gives both halves of the application the same settings.

    Values are written in wx's format (bools as ``1``/``0``, no section
    header) so the GUI reads back anything the CLI writes.
    """

    def __init__(self, path):
        self._path = Path(path)
        self._values: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        try:
            text = self._path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", ";", "[")):
                continue
            key, sep, value = line.partition("=")
            if sep:
                self._values[key.strip()] = value.strip()

    def Read(self, key, default=""):
        return self._values.get(key, default)

    def ReadBool(self, key, default=False):
        raw = self._values.get(key)
        if raw is None:
            return default
        return raw.strip().lower() in ("1", "true", "yes", "on")

    def Write(self, key, value) -> bool:
        self._values[str(key)] = "" if value is None else str(value)
        return True

    def WriteBool(self, key, value) -> bool:
        return self.Write(key, "1" if value else "0")

    def DeleteEntry(self, key, *a, **k) -> bool:
        self._values.pop(str(key), None)
        return True

    def GetNumberOfEntries(self, *a, **k) -> int:
        return len(self._values)

    def Flush(self) -> bool:
        from .atomic import atomic_write_text

        body = "".join(f"{k}={v}\n" for k, v in sorted(self._values.items()))
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(self._path, body)
        except OSError:
            logger.debug("could not write %s", self._path, exc_info=True)
            return False
        return True


# The copy of the settings file kept from the last time Ficary started
# with a sound one, beside the settings file itself.
LAST_GOOD_SETTINGS_NAME = "settings.last-good.ini"

# Whether this run has checked the settings file yet. Each window makes
# its own Prefs; the check, and the copy it keeps, belong to the first.
_settings_checked = False
_settings_check_lock = threading.Lock()


def _looks_damaged(body: bytes) -> bool:
    """What a power cut part-way through a save leaves: nothing, or
    zeros where the text should be.

    wx writes UTF-8, which never has a zero byte. A file saved by hand
    as UTF-16 (Notepad's "Unicode") is full of them but is sound: wx
    reads it by its byte-order mark, so a file starting with one is not
    taken for damage."""
    if body.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    return not body.strip() or b"\x00" in body


def _check_settings_file() -> None:
    """Once per run, before the settings are read: if the settings file
    is damaged, keep it aside and put back the last good copy; if it is
    sound, keep it as the last good copy.

    wx writes the settings file itself, through a temporary file and a
    rename but without flushing it to the disk, so a power cut soon
    after a save can leave a file of zeros or nothing at all. wx then
    read no settings, the next save wrote the defaults over the file,
    and the library folder, cookies and keys were gone without a word.
    """
    global _settings_checked
    with _settings_check_lock:
        if _settings_checked:
            return
        _settings_checked = True
    from .atomic import atomic_write_bytes

    try:
        path = portable.settings_file()
        if not path.is_file():
            return
        body = path.read_bytes()
        good = path.with_name(LAST_GOOD_SETTINGS_NAME)
        if not _looks_damaged(body):
            # Private, like the settings: it holds the same cookies and keys.
            atomic_write_bytes(good, body)
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        aside = path.with_name(f"{path.stem}.unreadable-{stamp}-{uuid.uuid4().hex[:8]}{path.suffix}")
        path.rename(aside)
        try:
            saved = good.read_bytes()
        except OSError:
            saved = b""
        if saved and not _looks_damaged(saved):
            atomic_write_bytes(path, saved)
            logger.warning(
                "Ficary's settings file was damaged, probably by a power "
                "cut, so it was kept as %s and the settings from the last "
                "time Ficary started were put back.",
                aside.name,
            )
        else:
            logger.warning(
                "Ficary's settings file was damaged, probably by a power "
                "cut, so it was kept as %s and Ficary started with its "
                "default settings.",
                aside.name,
            )
    except OSError:
        logger.debug("Could not check the settings file", exc_info=True)


class Prefs:
    """Thin wrapper over wx.Config with string and bool accessors."""

    def __init__(self):
        self.last_save_error = ""
        _check_settings_file()
        # Portable frozen build: keep settings.ini next to the exe
        # (or in the writable-fallback dir). Pip-installed / dev mode
        # uses the platform default so users keep their existing prefs.
        #
        # CLI-only installs may not have wxPython — the tool still works
        # with a read-only fallback that returns DEFAULTS and quietly
        # swallows set()/set_bool() calls. The GUI install path always
        # has wx, so users never hit this branch in practice.
        self._cfg = None
        try:
            import wx
        except ImportError:
            # No wx at all (a CLI-only install): read the same file the
            # app writes rather than returning bare defaults.
            self._cfg = _FileStore(portable.settings_file())
            return

        if (
            wx.GetApp() is None
            and not portable.is_frozen()
            and (os.name != "nt" or portable.settings_file().exists())
        ):
            # A command-line run, on a platform where the settings live
            # in a file. wx cannot resolve its standard paths without an
            # app (it prints an assertion on every read and answers with
            # the data directory), so read that file directly.
            #
            # Windows is excluded unless the file exists: there the
            # application's settings live in the registry, which
            # ``wx.Config`` reaches without a running app.
            self._cfg = _FileStore(portable.settings_file())
            return

        try:
            if portable.is_frozen() or _native_config_collides(wx):
                self._cfg = wx.FileConfig(
                    appName="ficary",
                    localFilename=str(portable.settings_file()),
                    style=wx.CONFIG_USE_LOCAL_FILE,
                )
                if not portable.is_frozen():
                    _migrate_native_wx_config(self._cfg)
            else:
                self._cfg = wx.Config("ficary")
        except Exception:
            # wx is importable but unusable here — most often a CLI
            # process with no wx.App. Fall back to reading the settings
            # file directly so a command-line run honours the same
            # library folder, format and credentials as the app.
            logger.debug("wx preferences store unavailable", exc_info=True)
            self._cfg = _FileStore(portable.settings_file())
            return
        if not portable.is_frozen():
            _migrate_legacy_wx_config(self._cfg)

        _migrate_output_dir_to_library(self._cfg)

    def get(self, key: str, default=None):
        if self._cfg is None:
            return default if default is not None else DEFAULTS.get(key)
        val = self._cfg.Read(key, "")
        return val if val else (default if default is not None else DEFAULTS.get(key))

    def set(self, key: str, value) -> None:
        if self._cfg is None:
            return
        written = self._cfg.Write(key, "" if value is None else str(value))
        self._record_save_result(key, written and self._cfg.Flush())

    def get_bool(self, key: str, default: bool = None) -> bool:
        if default is None:
            default = DEFAULTS.get(key, False)
        if self._cfg is None:
            return default
        return self._cfg.ReadBool(key, default)

    def set_bool(self, key: str, value: bool) -> None:
        if self._cfg is None:
            return
        written = self._cfg.WriteBool(key, bool(value))
        self._record_save_result(key, written and self._cfg.Flush())

    def _record_save_result(self, key: str, ok) -> None:
        """Remember a failed write instead of letting it pass silently.

        ``Write``/``Flush`` return False when the store cannot be
        written. Ignoring that is how a whole session's settings could
        appear saved and be gone at the next launch.
        """
        if ok:
            self.last_save_error = ""
            return
        self.last_save_error = (
            f"Could not save the {key!r} setting. Check that "
            f"{portable.settings_file()} is writable."
        )
        logger.warning("%s", self.last_save_error)

    def flush(self) -> None:
        """Force any in-memory wx.Config buffer to disk/registry now.

        Every `set`/`set_bool` already flushes, but we call this
        explicitly before spawning a child process in the auto-update
        restart path so the child can't race ahead and read stale
        values that we just wrote.
        """
        if self._cfg is None:
            return
        try:
            self._cfg.Flush()
        except Exception:
            pass
