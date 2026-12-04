"""Portable-build path resolution.

The Windows release ships as a zip that unpacks to a single folder:

    ficary/
      ficary.exe              <- sys.executable when frozen
      _internal/              <- PyInstaller bundle
      settings.ini            <- GUI preferences (was: Windows registry)
      cache/                  <- chapter cache (was: ~/.cache/ficary)
        huggingface/          <- HF Hub model downloads (via HF_HOME)
      neural/
        py/                   <- embedded Python for neural backends
        deps/                 <- pip-installed neural backends
      booknlp_models/         <- BookNLP weights (was: ~/booknlp_models)

``portable_root()`` returns the folder everything should live in. For a
frozen build that's the exe's directory when it's writable; if the user
unzipped into something read-only like ``C:\\Program Files\\`` we fall
back to ``%LOCALAPPDATA%\\ficary\\`` so the app still works. For a
pip-installed ficary we return ``~/.ficary/`` so the two install flavors
don't stomp on each other's data.

``setup_env()`` is called once from :mod:`ficary.__init__` before any
other submodule is imported. It creates the root directory and — only
for frozen builds — overrides ``HOME``/``USERPROFILE`` so third-party
libraries that resolve ``~`` (notably BookNLP, which hardcodes
``~/booknlp_models``) land inside the portable folder rather than the
user's actual home directory.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

_logger = logging.getLogger(__name__)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _exe_dir() -> Path:
    """Directory containing ficary.exe (or the launcher script in dev)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path.home() / ".ficary"  # dev fallback — never used in practice


# Windows folders where unprivileged processes can't write by policy.
# We fall back to %LOCALAPPDATA% only when the exe actually lives
# inside one of these — NOT based on a probe file, because post-update
# the exe dir can be briefly "un-writable" (AV scanning the freshly
# extracted ficary.exe, OneDrive sync, residual handles from
# ZipExtractor). A transient probe failure used to trip the fallback
# and leave a ghost ``%LOCALAPPDATA%\ficary\`` with empty ``cache/``
# and ``neural/`` subdirs next to an otherwise-healthy portable
# install.
_SYSTEM_PROTECTED_ENV_ROOTS = (
    "ProgramFiles",
    "ProgramFiles(x86)",
    "ProgramW6432",
    "SystemRoot",
)


def _system_protected_roots() -> list[str]:
    """List of normalized Windows system directory prefixes that are
    read-only for unprivileged users. Empty on non-Windows."""
    if sys.platform != "win32":
        return []
    roots: list[str] = []
    for env in _SYSTEM_PROTECTED_ENV_ROOTS:
        v = os.environ.get(env)
        if v:
            roots.append(os.path.normcase(os.path.normpath(v)))
    # WindowsApps (Microsoft Store sandbox) — writes fail silently or
    # are redirected to a per-package virtualized location. Not
    # somewhere a portable unzip would normally land, but users do
    # surprising things.
    localappdata = os.environ.get("LOCALAPPDATA")
    if localappdata:
        roots.append(os.path.normcase(os.path.normpath(
            str(Path(localappdata) / "Microsoft" / "WindowsApps")
        )))
    return roots


def _is_system_protected(p: Path) -> bool:
    """True when ``p`` lives inside a path where unprivileged writes
    fail by OS policy rather than by transient locks."""
    try:
        here = os.path.normcase(os.path.normpath(str(p.resolve())))
    except OSError:
        here = os.path.normcase(os.path.normpath(str(p)))
    for root in _system_protected_roots():
        root_trim = root.rstrip("\\/")
        if here == root_trim or here.startswith(root_trim + os.sep):
            return True
    return False


def _fallback_root() -> Path:
    """Used only when the exe dir is inside a system-protected path."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "ficary"
    return Path.home() / ".ficary"


_cached_root: Path | None = None


def _macos_data_root() -> Path:
    """Data root for the frozen macOS build.

    Unlike Windows, data must NOT live next to the executable: the exe
    sits inside ficary.app, and the self-updater replaces the whole
    bundle atomically (see ``self_update``) — anything stored inside
    it would vanish on the first update. Application Support is the
    platform-native home for it.
    """
    return Path.home() / "Library" / "Application Support" / "ficary"


def portable_root() -> Path:
    """Directory that holds all portable data. Cached after first call."""
    global _cached_root
    if _cached_root is not None:
        return _cached_root
    if is_frozen():
        if sys.platform == "darwin":
            _cached_root = _macos_data_root()
        else:
            here = _exe_dir()
            _cached_root = _fallback_root() if _is_system_protected(here) else here
    else:
        _cached_root = Path.home() / ".ficary"
    _cached_root.mkdir(parents=True, exist_ok=True)
    return _cached_root


def settings_file() -> Path:
    return portable_root() / "settings.ini"


def cache_dir() -> Path:
    return portable_root() / "cache"


def neural_dir() -> Path:
    return portable_root() / "neural"


def soundscapes_dir() -> Path:
    """JSON soundscape definitions live here."""
    return portable_root() / "soundscapes"


def sounds_dir() -> Path:
    """User-supplied ambient sound files referenced by soundscapes."""
    return portable_root() / "sounds"


def booknlp_home() -> Path:
    """Directory BookNLP will see as the user's home, so its hardcoded
    ~/booknlp_models lands inside the portable folder. BookNLP creates
    the ``booknlp_models`` subdirectory itself on first run."""
    return portable_root()


_env_set = False

# What setup_env moves into the portable folder in a frozen build, and the
# names it keeps their first values under. A program Ficary starts that
# must find the person's own files is given them back
# (:func:`home_variables_for_programs`): Claude Code reads its sign-in
# from the home folder, and in the portable folder found none, so every
# request said "Not logged in" (Matt, 2026-12-04). They are kept in the
# environment and not in this module so that a Ficary started by this
# one, as an update starts the new version, inherits what was found
# first instead of taking the moved values for the person's own.
_HOME_VARIABLES = ("HOME", "USERPROFILE")
_KEPT_PREFIX = "FICARY_ORIGINAL_"
_HOME_MOVED = "FICARY_HOME_MOVED"
HOME_BOOKKEEPING_VARIABLES = (
    _HOME_MOVED, *(_KEPT_PREFIX + name for name in _HOME_VARIABLES),
)


def _same_folder(path: str, root: Path) -> bool:
    try:
        return os.path.normcase(os.path.abspath(path)) == os.path.normcase(
            os.path.abspath(str(root))
        )
    except (OSError, ValueError):
        return False


def _keep_home_variables(root: Path) -> None:
    """Keep HOME and USERPROFILE as they are, before setup_env moves them.

    Done once in a line of Ficary processes: one started by a Ficary that
    has kept them already finds the moved values, and the kept ones it
    inherited stay. A value that is already the portable folder is not
    kept either: a Ficary from before this was added moved it and kept
    nothing (the version an update replaces starts the new one), and the
    person's own folder is then asked of the system instead.
    """
    if os.environ.get(_HOME_MOVED) == "1":
        return
    for name in _HOME_VARIABLES:
        value = os.environ.get(name)
        if value and not _same_folder(value, root):
            os.environ[_KEPT_PREFIX + name] = value
    os.environ[_HOME_MOVED] = "1"


def _windows_profile_folder() -> str | None:
    """The person's own folder as Windows knows it (its "Profile" known
    folder), whatever USERPROFILE says. None when Windows won't say."""
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        profile = GUID.from_buffer_copy(
            uuid.UUID("5E6C858F-0E22-4760-9AFE-EA3317B67173").bytes_le
        )
        shell32 = ctypes.WinDLL("shell32")
        ole32 = ctypes.WinDLL("ole32")
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None
        found = ctypes.c_void_p()
        failed = shell32.SHGetKnownFolderPath(ctypes.byref(profile), 0, None, ctypes.byref(found))
        try:
            if failed or not found.value:
                return None
            return ctypes.wstring_at(found.value) or None
        finally:
            # Freed whether or not the call worked, as its manual asks.
            ole32.CoTaskMemFree(found)
    except Exception:  # noqa: BLE001 - the caller manages without it
        _logger.debug("Windows would not say where the profile folder is", exc_info=True)
        return None


def _home_from_the_system() -> str | None:
    """The person's own home folder from the system, not the environment."""
    if sys.platform == "win32":
        return _windows_profile_folder()
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_dir or None
    except (ImportError, KeyError, OSError):
        return None


def home_variables_for_programs(environment=None) -> dict[str, str | None]:
    """HOME and USERPROFILE as they were before setup_env moved them, for
    a program Ficary starts that must find the person's own files.

    Empty when they were not moved (any build but a frozen one). Otherwise
    a value for each: the one kept, or None to leave it unset, as it was.
    Where nothing was kept for the one this system's programs read the
    home folder from (USERPROFILE on Windows, HOME elsewhere), the folder
    is asked of the system. ``environment`` is the one to read, by
    default this process's.
    """
    if environment is None:
        environment = os.environ
    if environment.get(_HOME_MOVED) != "1":
        return {}
    values: dict[str, str | None] = {
        name: environment.get(_KEPT_PREFIX + name) or None for name in _HOME_VARIABLES
    }
    own = "USERPROFILE" if sys.platform == "win32" else "HOME"
    if values[own] is None:
        values[own] = _home_from_the_system()
    return values


def real_home() -> Path:
    """The person's own home folder, wherever setup_env has pointed ``~``."""
    own = "USERPROFILE" if sys.platform == "win32" else "HOME"
    value = home_variables_for_programs().get(own)
    return Path(value) if value else Path.home()


def setup_env() -> None:
    """Create subdirs and redirect ``HOME``/``USERPROFILE`` so libraries
    that expand ``~`` (BookNLP) land inside the portable folder.

    Only mutates the environment for frozen builds — pip-installed
    ficary keeps the user's real home untouched. Idempotent.
    """
    global _env_set
    if _env_set:
        return
    # Carry pre-rename (ffn-dl) data + cache dirs over to their Ficary
    # names before anything creates the new ones. No-op for frozen builds.
    from . import legacy
    legacy.migrate_data_dirs()
    root = portable_root()
    _migrate_macos_bundle_data(root)
    # Always ensure the core subdirs exist — cheap and makes the folder
    # self-explanatory when the user browses into it. booknlp_models is
    # omitted: BookNLP creates it itself on first download, and pre-
    # creating leaves an empty folder for users who never run neural
    # attribution.
    for sub in ("cache", "neural"):
        (root / sub).mkdir(parents=True, exist_ok=True)

    # Unify the HuggingFace download cache with ficary's own cache dir.
    # Without this HF lands in ``<HOME>/.cache/huggingface/`` which — once
    # ``HOME`` is redirected below — shows up as a hidden ``.cache/``
    # folder next to the visible ``cache/`` folder, which is just
    # confusing. Migrate any pre-existing download so users don't re-
    # fetch the ~300 MB BERT weights.
    hf_home = root / "cache" / "huggingface"
    _migrate_hf_cache(root / ".cache" / "huggingface", hf_home)
    os.environ.setdefault("HF_HOME", str(hf_home))

    if is_frozen():
        # BookNLP's model loader does os.path.expanduser("~/booknlp_models").
        # On Windows that checks USERPROFILE first, HOMEDRIVE+HOMEPATH
        # second, HOME last; on POSIX it checks HOME. Set both so the
        # override works on every platform we might run on. What they
        # were is kept first, for programs that need the real ones.
        _keep_home_variables(root)
        home_str = str(root)
        os.environ["HOME"] = home_str
        if sys.platform == "win32":
            os.environ["USERPROFILE"] = home_str

        # Keep Playwright's ~400 MB browser binary inside the portable
        # folder so "delete the ficary folder" actually reclaims every
        # byte the app put on disk. Default would land under
        # ``%LOCALAPPDATA%\\ms-playwright``, which survives an
        # uninstall and surprises users who expect the portable
        # layout to be self-contained. Restricted to frozen builds so
        # pip-installed users keep whatever Playwright config they
        # already have (they may have run ``playwright install`` at
        # the default path before touching ficary). ``setdefault`` so
        # an explicit override the user set still wins.
        os.environ.setdefault(
            "PLAYWRIGHT_BROWSERS_PATH",
            str(root / "playwright-browsers"),
        )
    _env_set = True


# Data entries earlier macOS builds wrote into Contents/MacOS/ (the old
# portable_root there). Everything else in that directory is PyInstaller
# payload and must stay.
_MACOS_BUNDLE_DATA_ENTRIES = (
    "settings.ini",
    "cache",
    "neural",
    "soundscapes",
    "sounds",
    "booknlp_models",
    "playwright-browsers",
    ".cache",
)


def _migrate_macos_bundle_data(root: Path) -> None:
    """Move data an older macOS build kept inside the .app bundle.

    Earlier frozen builds used the exe dir (Contents/MacOS/) as the
    portable root on every platform. On macOS the root now lives in
    Application Support so a whole-bundle update can't destroy it —
    this carries any existing data across, entry by entry, using the
    same only-when-target-missing rule as :func:`_migrate_hf_cache`.
    """
    if not (is_frozen() and sys.platform == "darwin"):
        return
    old_root = Path(sys.executable).resolve().parent
    if old_root == root:
        return
    import shutil
    for name in _MACOS_BUNDLE_DATA_ENTRIES:
        old = old_root / name
        new = root / name
        try:
            if not old.exists() or new.exists():
                continue
            shutil.move(str(old), str(new))
            _logger.info("Migrated %s out of the app bundle to %s", name, new)
        except OSError as exc:
            _logger.warning(
                "Could not migrate %s from the app bundle to %s: %s",
                name, new, exc,
            )


def _migrate_hf_cache(old: Path, new: Path) -> None:
    """Move a pre-existing HuggingFace cache from ``old`` to ``new``.

    Only fires when ``old`` exists and ``new`` doesn't — any other state
    (already migrated, fresh install, both exist because the user has
    been tinkering) is left alone so we never clobber real data.
    Failures are swallowed: the worst case is HF re-downloads into the
    new path on first use.
    """
    try:
        if not old.exists() or new.exists():
            return
        new.parent.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.move(str(old), str(new))
        # Clean up the now-empty ``.cache`` parent if nothing else is
        # in there. ``rmdir`` silently refuses if it isn't empty, so
        # this is safe when other tools happen to share that folder.
        try:
            old.parent.rmdir()
        except OSError:
            pass
    except OSError as exc:
        # ``shutil.move`` of a multi-GB BERT cache can fail mid-copy on
        # cross-device, low-disk, or permission errors. Log so the user
        # has a clue why HF re-downloads everything on the next launch
        # (and so partial-state issues don't go unnoticed across
        # repeated failed migrations).
        _logger.warning(
            "HF cache migration from %s to %s failed: %s. "
            "Manual cleanup may be needed if both paths now exist.",
            old, new, exc,
        )
