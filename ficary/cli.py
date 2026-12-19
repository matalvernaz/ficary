"""Command-line interface for ficary."""

import argparse
import contextlib
import copy
import html
import logging
import os
import re
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from . import activity
from . import legacy as _legacy
from .ao3 import AO3LockedError
from .download_queue import DownloadQueues
from .exporters import (
    CHAPTER_NOTES_MODES,
    DEFAULT_CHAPTER_NOTES,
    DEFAULT_HTML_STYLE,
    DEFAULT_TEMPLATE,
    EXPORTERS,
    ExportStopped,
    HTML_STYLES,
    check_format_deps,
)
from . import chapter_match
from .merge import merge_stories
from .erotica import LiteroticaScraper
from .erotica.literotica import MERGED_SERIES_CHAPTERS_PER_PART
from .logging_utils import problems_for_the_log_only
from .models import Story, merge_chapter_lists, parse_chapter_spec
from .scraper import (
    CloudflareBlockError,
    CloudflareChallengeError,
    RateLimitError,
    SignInRequiredError,
    StoryNotFoundError,
)
from .sites import (
    detect_scraper as _detect_site,
    extract_story_url,
    is_author_url as _is_author_url,
    is_forum_url as _is_forum_url,
    is_series_url as _is_series_url,
    site_display_name,
    supported_sites as _supported_sites,
)
from .updater import (
    ChaptersNotReadableError,
    count_chapters,
    extract_source_url,
    extract_status,
    read_chapters,
)
from .wattpad import WattpadPaidStoryError
from .webnovel import WebnovelLockedStoryError


if TYPE_CHECKING:  # annotation-only; avoids importing the library at startup
    from .library.index import LibraryIndex

logger = logging.getLogger(__name__)

# Errors that a per-item download can raise and that we want to handle
# by recording the failure and moving on, rather than aborting the
# whole batch. Kept narrower than bare ``Exception`` so programming
# bugs (AttributeError, KeyError on missing fields) still surface.
_DOWNLOAD_EXPECTED_ERRORS = (
    RateLimitError,
    CloudflareBlockError,
    StoryNotFoundError,
    AO3LockedError,
    WattpadPaidStoryError,
    ValueError,
    OSError,
    ImportError,
)


def _tts_providers_from_args(args: argparse.Namespace) -> list[str] | None:
    """Resolve the ``--tts-providers`` flag into a list, or None to
    mean "all installed providers". Order is preserved so a user-
    listed sequence determines voice-pool priority."""
    raw = getattr(args, "tts_providers", None)
    if not raw:
        return None
    out: list[str] = []
    for tok in str(raw).split(","):
        name = tok.strip().lower()
        if name and name not in out:
            out.append(name)
    return out or None


def _llm_config_from_args(args: argparse.Namespace) -> dict | None:
    """Build the kwargs dict that ``generate_audiobook`` forwards to the
    LLM attribution backend, or None if --attribution != llm.

    Resolution order: explicit --llm-* flag > matching env var > GUI
    pref (read via ``prefs.Prefs``) > sensible default. The provider
    determines which env var supplies the key when --llm-api-key is
    omitted (``OPENAI_API_KEY`` / ``ANTHROPIC_API_KEY`` /
    ``OPENROUTER_API_KEY`` for the openai-compatible bucket)."""
    if getattr(args, "attribution", None) != "llm":
        return None

    from . import prefs as _prefs_mod

    cli_prefs = _prefs_mod.Prefs()

    provider = (
        getattr(args, "llm_provider", None)
        or cli_prefs.get(_prefs_mod.KEY_LLM_PROVIDER)
        or "ollama"
    )
    model = (
        getattr(args, "llm_model", None)
        or cli_prefs.get(_prefs_mod.KEY_LLM_MODEL)
        or ""
    )
    endpoint = (
        getattr(args, "llm_endpoint", None)
        or cli_prefs.get(_prefs_mod.KEY_LLM_ENDPOINT)
        or ""
    )

    api_key = getattr(args, "llm_api_key", None) or ""
    if not api_key:
        env_for_provider = {
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "openai-compatible": "OPENROUTER_API_KEY",
        }
        env_var = env_for_provider.get(provider)
        if env_var:
            api_key = os.environ.get(env_var, "")
    if not api_key:
        api_key = cli_prefs.get(_prefs_mod.KEY_LLM_API_KEY) or ""
    if provider == "claude-code":
        model, endpoint, api_key = _claude_code_settings(args, cli_prefs, _prefs_mod)

    config = {
        "provider": provider,
        "model": model,
        "api_key": api_key,
        "endpoint": endpoint,
    }
    timeout_s = _resolve_llm_timeout(args, cli_prefs, _prefs_mod)
    if timeout_s > 0:
        config["request_timeout_s"] = timeout_s
    return config


def _claude_code_settings(args, cli_prefs, _prefs_mod) -> tuple[str, str, str]:
    """Model, program location and key for the Claude Code provider.

    The saved model, endpoint and key belong to whichever provider the
    AI settings window last saved. Read for Claude Code regardless,
    they handed it "llama3.1:8b" as its model and an Ollama address as
    its program. So they are used only when Claude Code is that
    provider; otherwise what the window keeps for Claude Code is used,
    and with no model anywhere, the one a new setup starts with. There
    is never a key: Claude Code uses the plan it is signed in to.
    """
    from .claude_code import DEFAULT_MODEL

    saved_provider = (cli_prefs.get(_prefs_mod.KEY_LLM_PROVIDER) or "").strip()
    if saved_provider == "claude-code":
        saved_model = cli_prefs.get(_prefs_mod.KEY_LLM_MODEL) or ""
        saved_endpoint = cli_prefs.get(_prefs_mod.KEY_LLM_ENDPOINT) or ""
    else:
        model_key, _key_key, endpoint_key = _prefs_mod.llm_provider_pref_keys(
            "claude-code"
        )
        saved_model = cli_prefs.get(model_key) or ""
        saved_endpoint = cli_prefs.get(endpoint_key) or ""
    model = getattr(args, "llm_model", None) or saved_model or DEFAULT_MODEL
    endpoint = getattr(args, "llm_endpoint", None) or saved_endpoint
    return model, endpoint, ""


def _resolve_llm_timeout(args, cli_prefs, _prefs_mod) -> int:
    """Resolve the per-request LLM timeout in seconds. Priority:
    ``--llm-timeout-s`` CLI flag → saved GUI pref → 0 (which signals
    attribution.py to fall back to ``FICARY_LLM_TIMEOUT_S`` then the
    300s built-in default). Never raises on bad input — non-positive
    or non-numeric values fall through as 0."""
    raw = getattr(args, "llm_timeout_s", None)
    if raw is not None:
        try:
            value = int(raw)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    try:
        pref = int(cli_prefs.get(_prefs_mod.KEY_LLM_REQUEST_TIMEOUT_S) or 0)
    except (TypeError, ValueError):
        pref = 0
    return pref if pref > 0 else 0


def _auto_index_exported(path) -> None:
    """Best-effort: record a just-exported file in the library index
    when it landed inside a configured library root (main or separate
    adult). Keeps the story list and the update tools current without
    a manual Scan Library. Silent no-op for files saved elsewhere;
    never raises — indexing must not fail an already-good download.
    """
    try:
        from .library.scanner import library_skip_reason, record_downloaded_file
        from .prefs import KEY_LIBRARY_ADULT_PATH, KEY_LIBRARY_PATH, Prefs

        prefs = Prefs()
        library_root = (
            prefs.get(KEY_LIBRARY_PATH, "") or ""
        ).strip() or None
        adult_root = (
            prefs.get(KEY_LIBRARY_ADULT_PATH, "") or ""
        ).strip() or None
        recorded = record_downloaded_file(
            path, library_root=library_root, adult_root=adult_root,
        )
        if recorded:
            print("  Added to library index.")
        else:
            print("  " + library_skip_reason(path, library_root, adult_root))
    except Exception:
        logger.debug("auto-index after export failed", exc_info=True)


def _llm_strip_notes_config(args: argparse.Namespace) -> dict | None:
    """Resolve the LLM config used by ``--llm-strip-notes`` exports.

    Mirrors :func:`_llm_config_from_args` but gates on
    ``args.llm_strip_notes`` (a separate user-facing toggle from the
    audiobook attribution backend) so a user can run an HTML/EPUB
    export with the LLM A/N backstop on without having opted in to
    the LLM-backed audiobook narrator. Reuses the same prefs/env
    plumbing so credentials / provider choice / model are configured
    once and shared between the two features.
    """
    if not getattr(args, "llm_strip_notes", False):
        return None

    from . import prefs as _prefs_mod

    cli_prefs = _prefs_mod.Prefs()

    provider = (
        getattr(args, "llm_provider", None)
        or cli_prefs.get(_prefs_mod.KEY_LLM_PROVIDER)
        or "ollama"
    )
    model = (
        getattr(args, "llm_model", None)
        or cli_prefs.get(_prefs_mod.KEY_LLM_MODEL)
        or ""
    )
    endpoint = (
        getattr(args, "llm_endpoint", None)
        or cli_prefs.get(_prefs_mod.KEY_LLM_ENDPOINT)
        or ""
    )

    api_key = getattr(args, "llm_api_key", None) or ""
    if not api_key:
        env_for_provider = {
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "openai-compatible": "OPENROUTER_API_KEY",
        }
        env_var = env_for_provider.get(provider)
        if env_var:
            api_key = os.environ.get(env_var, "")
    if not api_key:
        api_key = cli_prefs.get(_prefs_mod.KEY_LLM_API_KEY) or ""
    if provider == "claude-code":
        model, endpoint, api_key = _claude_code_settings(args, cli_prefs, _prefs_mod)

    config = {
        "provider": provider,
        "model": model,
        "api_key": api_key,
        "endpoint": endpoint,
    }
    timeout_s = _resolve_llm_timeout(args, cli_prefs, _prefs_mod)
    if timeout_s > 0:
        config["request_timeout_s"] = timeout_s
    return config


def _scrape_author_stories(
    url: str, args: argparse.Namespace,
) -> tuple[str, list[str]]:
    """Scrape an author page and return (author_name, [story_urls])."""
    scraper = _build_scraper(url, args)
    return scraper.scrape_author_stories(url)


def _scrape_series_works(
    url: str, args: argparse.Namespace,
) -> tuple[str, list[str]]:
    """Scrape an AO3 series and return (series_name, [work_urls])."""
    scraper = _build_scraper(url, args)
    return scraper.scrape_series_works(url)


def _scrape_forum_works(
    url: str, args: argparse.Namespace,
) -> tuple[str, list[dict]]:
    """List one forum section and return (section_name, [work_dicts]).

    Progress goes to stderr so a shell pipeline collecting story URLs
    off stdout isn't polluted by the sixty seconds of listing chatter a
    large section produces.
    """
    scraper = _build_scraper(url, args)
    return scraper.scrape_forum_works(
        url, progress=lambda line: print(line, file=sys.stderr),
    )


def _print_forum_sections(url: str, args: argparse.Namespace) -> None:
    """Print the board's story sections and how to download each.

    Reached when the user passes a board address with no section in it.
    Listing every section's threads would be tens of thousands of rows
    nobody asked for, so answer the question the address actually poses:
    what is here?
    """
    scraper = _build_scraper(url, args)
    sections = scraper.story_forums()
    if not sections:
        print(f"No story sections found at {url}", file=sys.stderr)
        return
    print("Story sections:")
    for section in sections:
        count = section.get("topics")
        threads = f"{count} threads" if isinstance(count, int) else "threads: ?"
        print(f"\n  {section['name']}  ({threads})")
        if section.get("description"):
            print(f"    {section['description']}")
        print(f"    {section['url']}")
    print(
        "\nPass one of those addresses to download from that section.",
    )


def _bulk_extract(
    url: str, args: argparse.Namespace,
) -> tuple[str, list[dict]]:
    """Classify ``url`` and run the matching list-page extractor.

    Returns ``(label, [work_dict, ...])``. The label is the page's
    human-readable name (author, series title, search keywords, etc.)
    or "Search results" / similar fallback. Single-story URLs come
    back as a one-element list so the CLI dispatch is uniform.
    """
    from . import url_classifier

    ref = url_classifier.classify(url)
    if ref is None or ref.kind == "unknown":
        raise ValueError(
            f"Could not classify URL as a known list page: {url}"
        )
    if ref.kind == "story":
        # A single-story URL is a degenerate list — return it as one
        # entry so callers can treat both shapes the same.
        return url, [{
            "url": url,
            "title": "",
            "author": "",
            "words": "",
            "chapters": "",
            "rating": "",
            "fandom": "",
            "status": "",
            "updated": "",
        }]
    scraper = _build_scraper(url, args)
    method = getattr(scraper, ref.extractor)
    return method(url)


def _handle_merge_series(
    series_urls: list[str],
    args: argparse.Namespace,
    output_dir: Path,
) -> bool:
    """Download each series URL (AO3 or Literotica), merge its works, export as one file."""
    try:
        check_format_deps(args.format)
    except ImportError as exc:
        print(f"Missing dependency: {exc}", file=sys.stderr)
        return False
    all_ok = True
    for series_url in series_urls:
        scraper = _build_scraper(series_url, args)
        try:
            series_name, work_urls = scraper.scrape_series_works(series_url)
        except (RateLimitError, CloudflareBlockError, StoryNotFoundError) as exc:
            print(f"Error fetching series {series_url}: {exc}", file=sys.stderr)
            all_ok = False
            continue
        if not work_urls:
            print(f"No works found in series: {series_url}", file=sys.stderr)
            all_ok = False
            continue

        print(f"\nSeries: {series_name}")
        print(f"Downloading and merging {len(work_urls)} works...\n")
        stories = []
        for i, work_url in enumerate(work_urls, 1):
            print(f"  [{i}/{len(work_urls)}] {work_url}")
            def progress(current, total, title, cached):
                tag = " (cached)" if cached else ""
                print(f"      [{current}/{total}] {title}{tag}")
            work_scraper = _build_scraper(work_url, args)
            try:
                story = work_scraper.download(work_url, progress_callback=progress)
                stories.append(story)
            except _DOWNLOAD_EXPECTED_ERRORS as exc:
                logger.debug("Series part download failed: %s", exc, exc_info=True)
                print(f"    Error: {exc}", file=sys.stderr)
                all_ok = False

        if not stories:
            print(f"Nothing downloaded for series {series_name}.", file=sys.stderr)
            all_ok = False
            continue

        merged = merge_stories(series_name, series_url, stories)

        print(f"\n  Merged {len(stories)} works / {len(merged.chapters)} sections")
        if args.format == "audio":
            from .tts import generate_audiobook
            def audio_progress(current, total, title):
                print(f"  Synthesizing [{current}/{total}] {title}")
            path = generate_audiobook(
                merged, str(output_dir),
                progress_callback=audio_progress,
                speech_rate=args.speech_rate,
                attribution_backend=args.attribution,
                attribution_model_size=args.attribution_model_size,
                attribution_llm_config=_llm_config_from_args(args),
                enabled_tts_providers=_tts_providers_from_args(args),
                strip_notes=args.strip_notes,
                hr_as_stars=args.hr_as_stars,
                chapter_notes=args.chapter_notes,
            )
        else:
            exporter = EXPORTERS[args.format]
            path = exporter(
                merged, str(output_dir), template=args.name,
                hr_as_stars=args.hr_as_stars,
                strip_notes=args.strip_notes,
                html_style=args.html_style,
                chapter_notes=args.chapter_notes,
                llm_config=_llm_strip_notes_config(args),
                progress=print,
            )
        print(f"  Saved: {path}")
        _auto_index_exported(path)
    return all_ok


def _handle_merge_parts(
    series_name: str,
    series_url: str,
    work_urls: list[str],
    args: argparse.Namespace,
    output_dir: Path,
) -> bool:
    """Download an explicit list of work URLs and merge them into one file.
    Used for Literotica-style "series" detected from search-result titles.
    Tries to resolve the anchor part's canonical /series/se/<id> first so
    chapters that didn't appear in the search are still included; falls
    back to the passed-in work URLs if no series link can be found.
    """
    if not work_urls:
        print(f"No parts to merge for {series_name}.", file=sys.stderr)
        return False

    try:
        check_format_deps(args.format)
    except ImportError as exc:
        print(f"Missing dependency: {exc}", file=sys.stderr)
        return False

    # Resolve the anchor part to its canonical series (Literotica only).
    try:
        anchor_scraper = _build_scraper(work_urls[0], args)
        if isinstance(anchor_scraper, LiteroticaScraper):
            resolved = anchor_scraper.resolve_series_url(work_urls[0])
            if resolved:
                print(f"Resolved full series: {resolved}")
                try:
                    s_name, s_urls = anchor_scraper.scrape_series_works(resolved)
                    if s_urls:
                        series_url = resolved
                        series_name = s_name or series_name
                        work_urls = s_urls
                except _DOWNLOAD_EXPECTED_ERRORS as exc:
                    logger.debug("Series scrape failed", exc_info=True)
                    print(
                        f"  (Series scrape failed: {exc}); using known parts.",
                        file=sys.stderr,
                    )
    except _DOWNLOAD_EXPECTED_ERRORS as exc:
        logger.debug("Series URL resolution failed", exc_info=True)
        print(f"  (Couldn't resolve series URL: {exc})", file=sys.stderr)

    print(f"\nSeries: {series_name}")
    print(f"Downloading and merging {len(work_urls)} parts...\n")
    stories = []
    for i, work_url in enumerate(work_urls, 1):
        print(f"  [{i}/{len(work_urls)}] {work_url}")
        def progress(current, total, title, cached):
            tag = " (cached)" if cached else ""
            print(f"      [{current}/{total}] {title}{tag}")
        work_scraper = _build_scraper(work_url, args)
        try:
            stories.append(
                work_scraper.download(work_url, progress_callback=progress)
            )
        except _DOWNLOAD_EXPECTED_ERRORS as exc:
            logger.debug("Merge-parts download failed", exc_info=True)
            print(f"    Error: {exc}", file=sys.stderr)

    if not stories:
        print(f"Nothing downloaded for {series_name}.", file=sys.stderr)
        return False

    merged = merge_stories(series_name, series_url, stories)
    print(f"\n  Merged {len(stories)} parts / {len(merged.chapters)} sections")
    if args.format == "audio":
        from .tts import generate_audiobook
        def audio_progress(current, total, title):
            print(f"  Synthesizing [{current}/{total}] {title}")
        path = generate_audiobook(
            merged, str(output_dir),
            progress_callback=audio_progress,
            speech_rate=args.speech_rate,
            attribution_backend=args.attribution,
            attribution_model_size=args.attribution_model_size,
            attribution_llm_config=_llm_config_from_args(args),
            enabled_tts_providers=_tts_providers_from_args(args),
            strip_notes=args.strip_notes,
            hr_as_stars=args.hr_as_stars,
            chapter_notes=args.chapter_notes,
        )
    else:
        exporter = EXPORTERS[args.format]
        path = exporter(
            merged, str(output_dir), template=args.name,
            hr_as_stars=args.hr_as_stars,
            strip_notes=args.strip_notes,
            html_style=args.html_style,
            chapter_notes=args.chapter_notes,
            llm_config=_llm_strip_notes_config(args),
            progress=print,
        )
    print(f"  Saved: {path}")
    _auto_index_exported(path)
    return True


def _handle_subscribestar_story(
    urls: list[str], args: argparse.Namespace, output_dir: Path,
) -> bool:
    """Merge a SubscribeStar creator's ``"<TITLE> Pt.N"`` posts into one
    file. Driven by ``--subscribestar-story TITLE`` plus a creator URL;
    each part's linked Google Doc supplies the chapter text."""
    from .subscribestar import SubscribeStarScraper

    if not urls:
        print(
            "Error: --subscribestar-story needs a SubscribeStar creator URL "
            "(e.g. https://subscribestar.adult/<creator>).",
            file=sys.stderr,
        )
        return False
    creator_url = urls[0]
    if len(urls) > 1:
        print(
            "Note: --subscribestar-story uses the first URL only; "
            f"ignoring {len(urls) - 1} other(s).",
            file=sys.stderr,
        )

    scraper = _build_scraper(creator_url, args)
    if not isinstance(scraper, SubscribeStarScraper):
        print(
            f"Error: {creator_url} is not a subscribestar.adult creator URL.",
            file=sys.stderr,
        )
        return False
    if not scraper.has_auth:
        print(
            "Error: SubscribeStar is subscriber-only. Pass "
            "--subscribestar-cookie (or set $FICARY_SUBSCRIBESTAR_COOKIE).",
            file=sys.stderr,
        )
        return False

    try:
        check_format_deps(args.format)
    except ImportError as exc:
        print(f"Missing dependency: {exc}", file=sys.stderr)
        return False

    def progress(current, total, label, failed):
        print(f"  [{current}/{total}] {label}{' FAILED' if failed else ''}")

    print(f"Fetching '{args.subscribestar_story}' from {creator_url}...")
    try:
        story = scraper.download_creator_story(
            creator_url, args.subscribestar_story, progress_callback=progress,
        )
    except _DOWNLOAD_EXPECTED_ERRORS as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return False
    if not story.chapters:
        print(
            "No parts downloaded — check the story title and that the cookie "
            "is a live, subscribed session.",
            file=sys.stderr,
        )
        return False

    if args.format == "audio":
        from .tts import generate_audiobook

        path = generate_audiobook(
            story, str(output_dir),
            # Audio progress callbacks take three arguments.
            progress_callback=lambda c, t, title: progress(c, t, title, False),
            speech_rate=args.speech_rate,
            attribution_backend=args.attribution,
            attribution_model_size=args.attribution_model_size,
            attribution_llm_config=_llm_config_from_args(args),
            enabled_tts_providers=_tts_providers_from_args(args),
            strip_notes=args.strip_notes,
            hr_as_stars=args.hr_as_stars,
            chapter_notes=args.chapter_notes,
        )
    else:
        exporter = EXPORTERS[args.format]
        path = exporter(
            story, str(output_dir), template=args.name,
            hr_as_stars=args.hr_as_stars,
            strip_notes=args.strip_notes,
            html_style=args.html_style,
            chapter_notes=args.chapter_notes,
            llm_config=_llm_strip_notes_config(args),
            progress=print,
        )
    print(f"Saved: {path} ({len(story.chapters)} parts)")
    _auto_index_exported(path)
    return True


def _apply_library_autosort(args: argparse.Namespace) -> None:
    """If no explicit --output was passed and a library is configured,
    route fresh downloads into it. Sets args.output to the library
    root and stashes the template + misc folder on args so
    _download_one can compute the per-story subdirectory once the
    story metadata is known.

    No-op when the user passed --output or when the library path pref
    is empty. Safe to call multiple times.
    """
    if args.output is not None:
        return
    from .library.template import (
        DEFAULT_ADULT_FOLDER,
        DEFAULT_MISC_FOLDER,
        DEFAULT_ORIGINAL_FOLDER,
        DEFAULT_TEMPLATE,
    )
    from .prefs import (
        KEY_LIBRARY_ADULT_FOLDER,
        KEY_LIBRARY_ADULT_PATH,
        KEY_LIBRARY_MISC_FOLDER,
        KEY_LIBRARY_ORIGINAL_FOLDER,
        KEY_LIBRARY_PATH,
        KEY_LIBRARY_PATH_TEMPLATE,
        Prefs,
    )

    prefs = Prefs()
    library_path = (prefs.get(KEY_LIBRARY_PATH, "") or "").strip()
    if not library_path:
        return

    args.output = library_path
    args._library_autosort = True
    args._library_template = (
        prefs.get(KEY_LIBRARY_PATH_TEMPLATE) or DEFAULT_TEMPLATE
    )
    args._library_misc = (
        prefs.get(KEY_LIBRARY_MISC_FOLDER) or DEFAULT_MISC_FOLDER
    )
    args._library_original = (
        prefs.get(KEY_LIBRARY_ORIGINAL_FOLDER) or DEFAULT_ORIGINAL_FOLDER
    )
    args._library_adult = (
        prefs.get(KEY_LIBRARY_ADULT_FOLDER) or DEFAULT_ADULT_FOLDER
    )
    args._library_adult_path = (
        prefs.get(KEY_LIBRARY_ADULT_PATH, "") or ""
    ).strip()


def _library_subdir_for(
    story: Story, args: argparse.Namespace,
) -> Path | None:
    """Compute the library-relative directory for a just-scraped story.

    Returns None when auto-sort isn't enabled on these args (caller
    should use output_dir as-is). Uses only the directory part of
    the library template — the filename still comes from the usual
    name template so --name overrides keep working.
    """
    if not getattr(args, "_library_autosort", False):
        return None
    from .library.identifier import adapter_for_url
    from .library.template import (
        ADULT_FICTION_ADAPTERS,
        ORIGINAL_FICTION_ADAPTERS,
        parse_category,
        render,
    )
    from .updater import FileMetadata

    # Adapter-specific routing: the original-fiction and adult-only
    # sites get dedicated top-level folders rather than falling
    # through to per-fandom or misc buckets. Same justification in
    # both cases — a single visible subtree keeps that category of
    # work browsable on its own and surfaces "here is what I have
    # of this kind" without burying it in the fandom list.
    #
    # Original-fiction adapters (Royal Road today) keep a category
    # escape hatch: a user who manually attaches a category to an RR
    # download still gets that as the fandom. The category there is
    # a user-supplied override, not site-emitted noise.
    #
    # Adult adapters intentionally lose that escape hatch. The
    # erotica scrapers populate ``metadata['category']`` from URL
    # slugs (Lushstories' ``"bdsm"`` / ``"celebrity"`` / etc.) — a
    # kink or genre, not a fandom. Earlier code skipped the adult
    # routing whenever any ``category`` was set, which leaked
    # stories into per-kink folders like ``bdsm/`` instead of
    # ``Adult/``. The bucket is determined by the source site
    # adapter; that's exactly what :data:`ADULT_FICTION_ADAPTERS`
    # enumerates, and there's no legitimate reason an AFF / Lush /
    # Chyoa story should land under a kink-named folder.
    adapter = adapter_for_url(story.url or "")
    story_category = story.metadata.get("category")
    sorted_by_fandom = False
    if adapter in ORIGINAL_FICTION_ADAPTERS and not story_category:
        fandoms: list[str] = [
            getattr(args, "_library_original", None)
            or "Original Works"
        ]
    elif adapter in ADULT_FICTION_ADAPTERS:
        fandoms = [
            getattr(args, "_library_adult", None)
            or "Adult"
        ]
    else:
        # ``parse_category`` strips FFN's ``Books > `` breadcrumb prefix
        # and splits AO3's `` / ``-joined crossovers into individual
        # fandoms, while leaving clean single-fandom strings (FicWad,
        # MediaMiner, etc.) untouched.
        fandoms = parse_category(story_category)
        sorted_by_fandom = True

    md = FileMetadata(
        title=story.title,
        author=story.author,
        fandoms=fandoms,
        rating=story.metadata.get("rating"),
        status=story.metadata.get("status"),
        format=args.format or "epub",
    )
    full = render(
        md,
        template=args._library_template,
        misc_folder=args._library_misc,
    )
    subdir = full.parent
    if sorted_by_fandom:
        kept_in = _folder_the_library_keeps_this_fandom_in(story, fandoms, args, subdir)
        if kept_in is not None:
            return kept_in
    return subdir


def _folder_the_library_keeps_this_fandom_in(
    story: Story, fandoms: list[str], args: argparse.Namespace, subdir: Path,
) -> Path | None:
    """``subdir`` with its fandom folder swapped for the one the library already keeps this fandom in. None when there is nothing to swap, which is nearly always: the folder named after the fandom is there, or no folder holds its stories yet.

    The folder a story is sorted into is named after its fandom as the site names it. A library sorted by hand names its folders its own way, so the stories of one fandom can all be in a folder of another name, and the next download of it asked to make a second folder for the same fandom (2026-12-05: "it created a folder for a fandom I already have a folder for"). The library's index says where each fandom's stories are, which settles it without guessing from the names (``library/fandom_folders.py``).

    Never the reason a download fails: with no index to read, the story is sorted by the site's name, as before.
    """
    from .library.fandom_folders import (
        folder_a_fandom_is_kept_in, folders_that_are_no_fandoms, is_a_file_of,
    )

    # Only a story with one fandom has a fandom's folder. A crossover and a story with none go to the misc folder.
    if len(fandoms) != 1:
        return None
    fandom = fandoms[0]
    # And only when the template's first folder is the fandom: that is what makes the first part of every story's path its fandom folder.
    first_of_the_template = str(args._library_template).replace("\\", "/").split("/")[0]
    if first_of_the_template.strip() != "{fandom}":
        return None
    library = getattr(args, "output", None)
    if not library or not subdir.parts:
        return None
    library_root = Path(library).expanduser()
    # The folder named after the fandom is there: that is where the story goes, and the index is not read.
    if (library_root / subdir.parts[0]).is_dir():
        return None

    # The places the index has for this fandom's stories that hold no file now. The index is as old as the last scan, and a story moved or deleted since says nothing about the folder it was in.
    no_file_at = []

    def is_still_there(relpath: str) -> bool:
        there = is_a_file_of(library_root, relpath)
        if not there:
            no_file_at.append(relpath)
        return there

    try:
        from .library.index import LibraryIndex

        index = LibraryIndex.load()
        entries = [entry for _url, entry in index.stories_in(library_root)]
        folder = folder_a_fandom_is_kept_in(
            fandom,
            entries,
            not_fandom_folders=folders_that_are_no_fandoms(
                args._library_misc,
                getattr(args, "_library_adult", None),
                getattr(args, "_library_original", None),
            ),
            is_a_file=is_still_there,
        )
    except Exception:
        logger.debug("Could not look up where the library keeps %s stories", fandom, exc_info=True)
        return None
    # What was looked at, for the log file: the download this decides is on somebody else's computer. An index with no stories for the library is a library the index knows under another path, or one never scanned. Places with no file are stories moved or deleted since the last scan, which a fresh scan of the library puts right.
    logger.debug(
        "Fandom folder lookup for %s: the index has %d stories for this library, and %d of the places it has for this fandom's stories hold no file now; kept in %s.",
        fandom, len(entries), len(no_file_at), folder if folder is not None else "no folder",
    )
    if folder is None:
        return None
    logger.info(
        '"%s" goes in the %s folder, with the library\'s other %s stories.',
        story.title, folder, fandom,
    )
    return Path(folder, *subdir.parts[1:])


def _adult_root_override(story: Story, args: argparse.Namespace) -> Path | None:
    """Return the separate adult-library root for ``story``, or ``None``.

    When the user has configured a distinct adult-library path
    (``_library_adult_path``), adult-adapter downloads go there — a wholly
    separate location, not a subfolder of the main library — and the story
    lands flat in that root. Returns ``None`` for non-adult stories, when no
    adult path is set, or when library auto-sort isn't active, so the caller
    falls back to normal ``_library_subdir_for`` routing (which still honours
    the in-library ``<library>/<adult_folder>`` bucket).
    """
    if not getattr(args, "_library_autosort", False):
        return None
    adult_root = (getattr(args, "_library_adult_path", "") or "").strip()
    if not adult_root:
        return None
    from .library.identifier import adapter_for_url
    from .library.template import ADULT_FICTION_ADAPTERS

    if adapter_for_url(story.url or "") in ADULT_FICTION_ADAPTERS:
        return Path(adult_root).expanduser()
    return None


def _build_scraper(url: str, args: argparse.Namespace):
    """Build a scraper instance for the given URL using CLI args."""
    scraper_cls = _detect_site(url)
    kwargs = {
        "max_retries": args.max_retries,
        "use_cache": not args.no_cache,
    }
    # A fresh-copy re-pull (--refetch-all) must ignore the chapter cache,
    # or a chapter the author edited upstream is served stale from disk —
    # _materialise_chapters returns any cached chapter regardless of
    # skip_chapters, so cache-off is the only thing that forces a refetch.
    if getattr(args, "refetch_all", False):
        kwargs["use_cache"] = False
    if args.delay_min is not None and args.delay_max is not None:
        kwargs["delay_range"] = (args.delay_min, args.delay_max)
    elif args.delay_min is not None or args.delay_max is not None:
        d_min = args.delay_min if args.delay_min is not None else 1.0
        d_max = args.delay_max if args.delay_max is not None else 5.0
        kwargs["delay_range"] = (d_min, d_max)
    if args.chunk_size is not None:
        kwargs["chunk_size"] = args.chunk_size
    if getattr(args, "use_wayback", False):
        kwargs["use_wayback"] = True
    if getattr(args, "cf_solve", False):
        kwargs["cf_solve"] = True
    # FicHub fast-path is FFN-only and a first-download optimisation:
    # suppress it for --refetch-all (a deliberate fresh re-pull) so we
    # don't serve FicHub's possibly-stale copy when the user explicitly
    # asked to re-fetch from the source. ``use_fichub`` is an FFN-only
    # constructor kwarg, so guard the class like the chyoa case below.
    if getattr(args, "fichub", False) and not getattr(args, "refetch_all", False):
        from .scraper import FFNScraper
        if scraper_cls is FFNScraper:
            kwargs["use_fichub"] = True
    # Chyoa-specific: tree-walk depth cap. Only forward to the
    # ChyoaScraper constructor — other scrapers don't accept it and
    # ``**kwargs`` would surface an unrelated TypeError.
    from .erotica import ChyoaScraper
    if scraper_cls is ChyoaScraper:
        depth = getattr(args, "chyoa_max_depth", None)
        if depth is not None:
            kwargs["max_depth"] = depth
    # webnovel.com optional auth: a logged-in session cookie unlocks the
    # chapters the user has purchased. Guard by class like the cases above
    # so the kwarg never reaches a scraper that doesn't accept it.
    from .webnovel import WebnovelScraper
    if scraper_cls is WebnovelScraper:
        cookie = (
            getattr(args, "webnovel_cookie", None)
            or _legacy.getenv_compat("FICARY_WEBNOVEL_COOKIE")
        )
        if cookie:
            kwargs["session_cookie"] = cookie
    # AO3 optional auth: a logged-in session cookie unlocks restricted works
    # and private bookmarks. Same guard-by-class shape as webnovel above.
    from .ao3 import AO3Scraper
    if scraper_cls is AO3Scraper:
        cookie = (
            getattr(args, "ao3_cookie", None)
            or _legacy.getenv_compat("FICARY_AO3_COOKIE")
        )
        if cookie:
            kwargs["session_cookie"] = cookie
        # UA to pin with the cookie so a cf_clearance survives AO3's
        # Cloudflare challenge (bound to UA + IP + TLS fingerprint).
        user_agent = (
            getattr(args, "ao3_user_agent", None)
            or _legacy.getenv_compat("FICARY_AO3_USER_AGENT")
        )
        if user_agent:
            kwargs["session_user_agent"] = user_agent
    # ScribbleHub optional auth: a browser cookie both clears Cloudflare
    # (cf_clearance) and unlocks members-only / mature chapters.
    from .scribblehub import ScribbleHubScraper
    if scraper_cls is ScribbleHubScraper:
        cookie = (
            getattr(args, "scribblehub_cookie", None)
            or _legacy.getenv_compat("FICARY_SCRIBBLEHUB_COOKIE")
        )
        if cookie:
            kwargs["session_cookie"] = cookie
    # SubscribeStar auth is mandatory in practice — the feed is
    # subscriber-only, so without the cookie there's nothing to read.
    from .subscribestar import SubscribeStarScraper
    if scraper_cls is SubscribeStarScraper:
        cookie = (
            getattr(args, "subscribestar_cookie", None)
            or _legacy.getenv_compat("FICARY_SUBSCRIBESTAR_COOKIE")
        )
        if cookie:
            kwargs["session_cookie"] = cookie
    # StoriesOnline shows only the start of a story to someone not signed
    # in; a signed-in browser's cookie gets the whole story.
    from .erotica import StoriesOnlineScraper
    if scraper_cls is StoriesOnlineScraper:
        cookie = (
            getattr(args, "storiesonline_cookie", None)
            or _legacy.getenv_compat("FICARY_STORIESONLINE_COOKIE")
        )
        if cookie:
            kwargs["session_cookie"] = cookie
    return scraper_cls(**kwargs)


# Shared with the GUI update path — see models.merge_chapter_lists.
_merge_chapter_lists = merge_chapter_lists


def _merge_with_existing(
    new_story: Story,
    scraper,
    url: str,
    chapter_spec,
    *,
    update_path: Path,
    refetch_all: bool,
    status: Callable[[str], None],
    progress_callback,
) -> Story:
    """Return a complete Story by combining existing-file chapters with new ones.

    The update flow downloads only the new chapters (skip_chapters=existing)
    to save bandwidth, but the exporter needs the full chapter list. Rather
    than re-downloading chapters 1..existing from the upstream site — which
    burns minutes per story when the local chapter cache is empty — we read
    them back out of ``update_path``. A roundtrip through our own HTML/EPUB
    exporter recovers title, number, and body HTML verbatim.

    Falls back to a full re-download when:

    * ``refetch_all`` is set (user explicitly asked for a fresh copy —
      surfaces as ``--refetch-all`` on the CLI and a Force Full Refresh
      option in the GUI; covers the case where an author silently edited
      old chapters).
    * ``read_chapters`` raises — unsupported format (TXT), non-ficary
      export, or any other reason the existing file can't be parsed
      back. Keeps the update working even when the shortcut can't.
    """
    if refetch_all:
        status("\n  Re-downloading full story (--refetch-all)...")
        return scraper.download(
            url, skip_chapters=0, chapters=chapter_spec,
            progress_callback=progress_callback,
        )

    try:
        existing = read_chapters(update_path)
    except ChaptersNotReadableError as exc:
        logger.info("Can't merge in place (%s); re-downloading", exc)
        status(f"\n  Couldn't read existing chapters ({exc}); re-downloading...")
        return scraper.download(
            url, skip_chapters=0, chapters=chapter_spec,
            progress_callback=progress_callback,
        )

    status(
        f"\n  Merging {len(existing)} existing chapter(s) with "
        f"{len(new_story.chapters)} new."
    )
    merged, duplicates = _merge_chapter_lists(existing, new_story.chapters)
    if duplicates:
        status(
            f"  ({duplicates} chapter(s) replaced by re-downloaded versions)"
        )
    new_story.chapters = merged
    return new_story


# Defined beside the download queues, because the window raises it too.
# Kept importable from here for the command line's own callers.
from .download_queue import DownloadCancelled  # noqa: E402


def _raise_if_download_cancelled(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise DownloadCancelled("Stopped part-way through the story.")


class BriefReport:
    """How a library update in the desktop app wants one story reported by :func:`_download_one`.

    Its status pane used to get a line for every chapter and then the story's details, and with a dozen stories updating, the name of the one being updated was lost among them. With this, the pane gets one line when the story ends, naming it. What the download is doing meanwhile ("chapter 21 of 25", "saving") goes to ``now``, which the window shows in its status bar.
    """

    def __init__(self, name: str, now: Callable[[str], None]):
        self.name = name
        self.now = now
        # Why the story could not be downloaded, once it has failed.
        self.failure: str | None = None


def _story_name(entry: dict) -> str:
    """What an update calls a story: its title from the library index, on one line, or the file's name without its extension when the index has none."""
    title = " ".join(str(entry.get("title") or "").split())
    if title:
        return title
    return Path(str(entry["rel"])).stem


def _chapters(count: int) -> str:
    """'1 chapter', '5 chapters'."""
    return f"{count} chapter" if count == 1 else f"{count} chapters"


def _parts(count: int) -> str:
    """'1 part', '5 parts'."""
    return f"{count} part" if count == 1 else f"{count} parts"


def _new_parts(count: int) -> str:
    """'1 new part', '5 new parts'."""
    return f"{count} new part" if count == 1 else f"{count} new parts"


def _is_literotica_series(scraper, url: str) -> bool:
    """Whether ``url`` is a Literotica series, which a library holds as one merged book."""
    return isinstance(scraper, LiteroticaScraper) and LiteroticaScraper.is_series_url(url)


# The link merge_stories puts on each part's title page in a merged book.
_PART_LINK_RE = re.compile(r'<a\s[^>]*href="([^"]+)"[^>]*>\s*Original on ', re.IGNORECASE)


def _parts_in_merged_book(chapters) -> set[str]:
    """The Literotica parts a merged book holds, as story slugs, read from the link on each part's title page."""
    slugs = set()
    for chapter in chapters:
        for address in _PART_LINK_RE.findall(chapter.html or ""):
            try:
                slugs.add(LiteroticaScraper.parse_story_id(html.unescape(address)))
            except ValueError:
                continue
    return slugs


def _download_series_as_one(scraper, series_url: str, *, report_part, cancel_event=None, keeping=frozenset(), listing=None):
    """Download every part of a Literotica series and merge them into one book, as a series download does. Returns the merged story and how many parts it has.

    ``report_part(number, count, title)`` is told as each part arrives. An update must never write a book with fewer parts than the one it replaces, so this stops with a ValueError, before anything is written, when the series page no longer lists one of the parts in ``keeping`` (the slugs of the parts the book has) or when any part can't be downloaded. Parts already read come from the scraper's cache, so only the first page of each is asked for again. ``listing`` is the series page's ``(name, part addresses)`` when the caller has fetched it already.
    """
    series_name, part_urls = listing if listing is not None else scraper.scrape_series_works(series_url)
    if not part_urls:
        raise StoryNotFoundError(f"No parts were found in the series at {series_url}.")
    listed = {LiteroticaScraper.parse_story_id(part_url) for part_url in part_urls}
    gone = sorted(set(keeping) - listed)
    if gone:
        raise ValueError(
            f"the series page no longer lists {_parts(len(gone))} the book has "
            f"({', '.join(gone)}), so the book was left as it was rather than "
            "lose them. Download the series again as a new book to have the "
            "new parts too."
        )
    parts = []
    for number, part_url in enumerate(part_urls, 1):
        _raise_if_download_cancelled(cancel_event)
        try:
            part = scraper.download(part_url)
        except (RateLimitError, CloudflareBlockError, StoryNotFoundError, ValueError, OSError) as exc:
            raise ValueError(
                f"part {number} of {len(part_urls)} could not be downloaded, "
                f"so the book was left as it was: {_failure_reason(exc)}"
            ) from exc
        parts.append(part)
        report_part(number, len(part_urls), part.title)
    return merge_stories(series_name, series_url, parts), len(parts)


def _new_chapters(count: int) -> str:
    """'1 new chapter', '5 new chapters'."""
    return f"{count} new chapter" if count == 1 else f"{count} new chapters"


def _check_verdict(local: int, remote: int, *, in_parts: bool = False, site_count: int | None = None) -> str:
    """What the site's chapter count means for the copy in the library. ``in_parts`` says it in parts, for a series saved as one book, whose counts are its chapters (MERGED_SERIES_CHAPTERS_PER_PART to a part).

    ``site_count`` is given when the book was matched against the site's chapter list: ``remote`` is then the book's count plus the chapters it lacks, and the site's own count may be lower, when it has taken chapters down that the book keeps.
    """
    if site_count is not None and not in_parts:
        new = max(remote - local, 0)
        if new:
            verdict = f"{_new_chapters(new)}, {site_count} on the site"
        else:
            verdict = f"up to date, {_chapters(local)}"
        taken_down = local + new - site_count
        if taken_down > 0:
            verdict += f"; your copy keeps the {taken_down} the site took down"
        return verdict
    if in_parts:
        local //= MERGED_SERIES_CHAPTERS_PER_PART
        remote //= MERGED_SERIES_CHAPTERS_PER_PART
        units, new_ones = _parts, _new_parts
    else:
        units, new_ones = _chapters, _new_chapters
    if remote == local:
        return f"up to date, {units(remote)}"
    if remote > local:
        return f"{new_ones(remote - local)}, {remote} on the site"
    return (
        f"the site has {units(remote)}, fewer than the {local} here, "
        "so it is left alone"
    )


def _probe_for_update(scraper, entry: dict) -> int:
    """The chapter count an update would bring the book in ``entry`` to.

    For a site that lists its chapters, the book's chapters plus the site's it lacks, found by matching them (chapter_match), with the book's own count put in ``entry["local"]`` and the site's in ``entry["site_count"]``. After a site has taken chapters down its count can be below the book's while it has new chapters; counting alone never saw them. For other sites, for a book that can't be read, and for one none of whose chapters can be found on the site, the site's count, as before: the update then goes by position.
    """
    if not getattr(scraper, "lists_chapters", False):
        return scraper.probe_chapter_count(entry["url"])
    site = scraper.probe_chapter_list(entry["url"])
    if site is None:
        return scraper.probe_chapter_count(entry["url"])
    try:
        book = read_chapters(entry["path"])
    except ChaptersNotReadableError:
        return len(site)
    try:
        plan = chapter_match.plan_update(book, site)
    except chapter_match.CannotMatch:
        return len(site)
    entry["local"] = len(book)
    entry["site_count"] = len(site)
    return len(book) + len(plan.new_positions)


def _is_merged_series(entry: dict) -> bool:
    """Whether an update's ``entry`` is a series saved as one book (a Literotica series: the others are skipped)."""
    return LiteroticaScraper.is_series_url(entry["url"])


def _checking_sentence(checked: int, total: int, waiting: int) -> str:
    """The status bar while an update asks the sites for chapter counts."""
    stories = "story" if total == 1 else "stories"
    sentence = f"Checking for new chapters: {checked} of {total} {stories} checked"
    if waiting:
        sentence += f", {waiting} with new chapters so far"
    return sentence + "."


class BookCannotTakeUpdate(ValueError):
    """An update can't add to this book, and won't be able to until the book
    is replaced: a series saved as one book that doesn't say which parts it
    has, or whose parts can't be read from it. A ``ValueError``, so it is
    reported as one always was. ``why`` is the reason in a few words, for
    the note that leaves the story out of later updates."""

    def __init__(self, message: str, *, why: str):
        super().__init__(message)
        self.why = why


def _paywall_why(exc: BaseException) -> str:
    """A paywall's reason in its first sentence, for the note that leaves
    the story out of later updates. The rest is advice, given in full when
    the update failed."""
    text = " ".join(str(exc).split())
    head, found, _rest = text.partition(". ")
    return head if found else text.rstrip(".")


def _download_one(
    url: str,
    args: argparse.Namespace,
    output_dir: Path,
    *,
    update_path: Path | None = None,
    existing_chapters: int = 0,
    status_callback: Callable[[str], None] | None = None,
    on_export: Callable[[Path], None] | None = None,
    cancel_event: "threading.Event | None" = None,
    brief: BriefReport | None = None,
    on_nothing_new: Callable[[], None] | None = None,
    on_cannot_update: Callable[[str], None] | None = None,
    problems_to_the_log_only: bool = False,
) -> bool:
    """Download and export a single story. Returns True on success, False on error.

    ``status_callback`` receives every human-readable status line —
    the initial "Downloading..." message, each ``[N/T] chapter title``
    progress line, and the final "Saved to:" summary. Defaults to
    :func:`print` for CLI use; the library GUI passes its own callback
    so the per-chapter lines show up in the update log window (without
    this, the GUI goes silent for the duration of the download and
    feels like a hang).

    ``on_export`` (if given) is called with the exported file's
    :class:`Path` right after a successful export — the watchlist
    auto-downloader uses it to collect saved paths for the
    notification, without parsing them back out of status lines.

    ``cancel_event`` (if given) stops the story at the next chapter
    once it is set, by raising :class:`DownloadCancelled`. An audiobook
    render stops the same way, between pieces of speech, and so does the
    AI check for author's notes, between the chapters it checks. A story
    whose chapters have all arrived is still saved, unless that check is
    running on it.

    ``brief`` (a library update in the desktop app): each chapter, and
    then saving, goes to ``brief.now`` instead of a status line; the
    lines that only repeat what the update's own lines say (which
    story, its details, where it was saved) and the AI note check's
    line per chapter go to the debug log instead; and the story ends
    with one line naming it: updated, nothing new after all, or why it
    could not be.

    ``on_nothing_new`` (if given) is called when an update finds no new
    chapters, so the caller can stop counting the story as having some.

    ``on_cannot_update`` (if given) is called with the reason in a few
    words when the story failed in a way that will repeat while its book
    is unchanged: a paywall over every chapter asked for, or a book an
    update can't add to (:class:`BookCannotTakeUpdate`). Anything that
    may pass, a site blocking or rate-limiting the request say, is not
    reported to it.

    ``problems_to_the_log_only`` keeps why the story failed out of
    ``status_callback`` (and off stderr): the log file gets it, as it
    always does. A library update passes it for a story whose problems
    the window is not to show (``_run_update_queue``'s
    ``hide_problems_of``).
    """
    scraper = _build_scraper(url, args)
    status = status_callback if status_callback is not None else print

    def report_error(msg: str) -> None:
        """Say why the download failed where the caller will see it.

        The command line reads stderr. A GUI passes ``status_callback``
        and never looks at stderr, so a reason printed there vanished:
        a library update summarised such a story as "download failed
        (see log above)" with nothing above to see.
        """
        if problems_to_the_log_only:
            pass
        elif status_callback is not None:
            status_callback(msg)
        else:
            print(msg, file=sys.stderr)
        # The log file keeps it as well: a library update's lines go to
        # its status pane and nowhere else, so the reason a story failed
        # was gone once the window closed. Marked as already shown, so
        # neither the main window's status log nor the console repeats it.
        if msg.strip():
            logger.warning("%s", msg.strip(), extra={"ui_already_emitted": True})

    def routine(line: str) -> None:
        """A line the status pane gets unless ``brief`` asked for one line per story. Then it goes to the log file only: marked ``ui_already_emitted``, which the main window's status log leaves out at every log level. Unmarked, at Debug it landed there instead."""
        if brief is None:
            status(line)
        elif line.strip():
            logger.info("%s", line.strip(), extra={"ui_already_emitted": True})

    def brief_export_line(line: str) -> None:
        """A line from the exporter when ``brief`` is on. The AI note check says something about every chapter, an update's old ones included, which put a long run of lines back between the story's name and its outcome. Those are tagged "[AI notes]", and the exporter logs them itself, so they go no further. Its one-line tally at the end, and anything else, still goes to the pane."""
        if not line.lstrip().startswith("[AI notes]"):
            status(line)

    def report_failure(kind: str, exc: BaseException) -> None:
        """Say why the story could not be downloaded, naming it when ``brief`` is on, since its lines are no longer grouped under a heading."""
        if brief is None:
            report_error(f"{kind}: {exc}")
            return
        # For the update's own list of failures at the end.
        brief.failure = str(exc) if kind == "Error" else f"{kind}: {exc}"
        doing = "update" if update_path else "download"
        if kind == "Error":
            report_error(f'Could not {doing} "{brief.name}": {exc}')
        else:
            report_error(f'Could not {doing} "{brief.name}". {kind}: {exc}')

    # Set once the progress callback below has raised to stop the
    # download. A scraper that caught that (a broad ``except`` around a
    # helper that reports progress) would hand back a story short of
    # chapters, which must not be written over the book.
    stopped_part_way: list[int] = []

    def progress(current, total, title, cached):
        if brief is not None:
            brief.now(f"chapter {current} of {total}")
        else:
            tag = " (cached)" if cached else ""
            status(f"  [{current}/{total}] {title}{tag}")
        # Scrapers report each chapter right after saving it to the
        # cache, so a cancel lands between chapters and keeps
        # everything fetched so far.
        if cancel_event is not None and cancel_event.is_set():
            stopped_part_way.append(current)
            raise DownloadCancelled("Stopped part-way through the story.")

    # A Literotica series saved as one book is updated by downloading
    # every part again and merging them, the old parts from the cache.
    series_update = update_path is not None and _is_literotica_series(scraper, url)

    try:
        check_format_deps(args.format)
        story_id = None if series_update else scraper.parse_story_id(url)
        if series_update:
            routine(
                f"Checking the series at {url} "
                f"(existing file has {existing_chapters} chapters)..."
            )
        elif update_path:
            routine(
                f"Checking story {story_id} on {site_display_name(scraper.site_name)} "
                f"(existing file has {existing_chapters} chapters)..."
            )
        else:
            routine(f"Downloading story {story_id} from {site_display_name(scraper.site_name)}...")

        chapter_spec = parse_chapter_spec(getattr(args, "chapters", None))
        # Fresh-copies updates re-fetch every chapter, so skipping the
        # existing ones on the first download is pure waste — we'd
        # fetch the new chapters, throw them away, then re-fetch
        # everything from 1. Short-circuit to a single full fetch and
        # bypass the merge helper entirely below.
        refetch_all_update = bool(
            update_path and (getattr(args, "refetch_all", False) or series_update)
        )

        # Merge-feasibility pre-check. The merge-in-place shortcut
        # only works on ficary's own export shapes; foreign-format
        # files (FicLab, Calibre, older home-brew exports) raise
        # ChaptersNotReadableError when ``read_chapters`` runs against
        # them. Detecting that *before* the first download lets us
        # skip straight to a clean re-export with skip=0 — otherwise
        # we'd download with skip=existing, fail the merge, and
        # re-download with skip=0 (an extra metadata fetch and a
        # confusing "Downloading … re-downloading …" log pair). Also
        # caches the parsed chapters so the merge step below doesn't
        # re-read the file.
        existing_chapters_list: list | None = None
        legacy_format = False
        # The count the caller gave, kept for the never-remove check when
        # the book can't be read.
        book_count_given = existing_chapters
        if update_path is not None and not series_update:
            try:
                existing_chapters_list = read_chapters(update_path)
                # Authoritative count from the actual parsed file.
                # The caller-supplied ``existing_chapters`` came from
                # ``count_chapters``/the index and can disagree with
                # the parsed list (e.g., index out-of-date); trust
                # the file we just opened.
                existing_chapters = len(existing_chapters_list)
            except ChaptersNotReadableError as exc:
                if not refetch_all_update:
                    legacy_format = True
                    existing_chapters = 0
                    status(
                        f"\n  [legacy-format] {update_path.name}: {exc}.\n"
                        "  Doing a clean re-export under the existing "
                        "filename — this is a one-time conversion."
                    )

        initial_skip = (
            0 if (refetch_all_update or legacy_format) else existing_chapters
        )

        # A site that lists its chapters is matched against the book
        # instead of going by position, so after it has taken chapters
        # down only the ones the book lacks are downloaded and none of
        # the book's is lost (Matt's rule, 2026-11-24).
        update_plan = None
        if (
            update_path is not None
            and existing_chapters_list is not None
            and not refetch_all_update
            and not series_update
            and chapter_spec is None
        ):
            site_chapters = scraper.list_chapters(url) if getattr(scraper, "lists_chapters", False) else None
            if site_chapters is not None:
                try:
                    update_plan = chapter_match.plan_update(existing_chapters_list, site_chapters)
                except chapter_match.CannotMatch:
                    routine(
                        "  None of the book's chapters could be found on the "
                        "site by title, so it is updated by chapter count, as before."
                    )
            if update_plan is not None:
                if not update_plan.new_positions:
                    if on_nothing_new is not None:
                        on_nothing_new()
                    if brief is not None:
                        status(f'"{brief.name}" had no new chapters after all.')
                    else:
                        status("\n  Up to date — no new chapters.")
                    return True
        if refetch_all_update:
            routine(
                "  Fresh-copies mode — re-downloading every chapter."
            )

        # Webnovel locked-chapter stubs merged into an earlier update count
        # as existing chapters, so a later authenticated run never refetched
        # them — the placeholder was permanent short of --refetch-all. When
        # the user is logged in, fetch the stub ordinals alongside the new
        # tail; the number-dedupe merge below replaces each stub with the
        # real body. Logged out, retrying would just re-stub (and an
        # all-locked result raises), so leave the skip-count fast path alone.
        refetch_spec = None
        stub_count = 0
        if (
            existing_chapters_list is not None
            and not refetch_all_update
            and not legacy_format
            and chapter_spec is None
            and getattr(scraper, "has_auth", False)
        ):
            from . import webnovel as _webnovel
            if isinstance(scraper, _webnovel.WebnovelScraper):
                stub_numbers = sorted(
                    c.number for c in existing_chapters_list
                    if _webnovel.is_locked_stub(c.html)
                )
                if stub_numbers:
                    stub_count = len(stub_numbers)
                    refetch_spec = [(n, n) for n in stub_numbers]
                    refetch_spec.append((existing_chapters + 1, None))
                    named = f'"{brief.name}": ' if brief is not None else "  "
                    status(
                        f"{named}{stub_count} paywalled placeholder chapter(s) "
                        "in the existing file — retrying them with the "
                        "logged-in session."
                    )

        # Reading the existing file can take a moment on a long story;
        # a cancel that landed meanwhile stops before any request.
        _raise_if_download_cancelled(cancel_event)
        series_parts = 0
        if series_update:
            def report_part(number, count, title):
                if brief is not None:
                    brief.now(f"part {number} of {count}")
                else:
                    status(f"  [{number}/{count}] {title}")

            # Which parts the book has, so none of them can be lost.
            try:
                keeping = _parts_in_merged_book(read_chapters(update_path))
            except ChaptersNotReadableError as exc:
                raise BookCannotTakeUpdate(
                    f"its parts could not be read from the book ({exc}), so "
                    "it was left as it was",
                    why=(
                        "its parts could not be read from the book; download "
                        "the series again to have the new parts"
                    ),
                ) from exc
            if not keeping:
                raise BookCannotTakeUpdate(
                    "the book doesn't say which parts it has, so it was left "
                    "as it was. Download the series again to have the new parts.",
                    why=(
                        "the book doesn't say which parts it has; download "
                        "the series again to have the new parts"
                    ),
                )
            story, series_parts = _download_series_as_one(
                scraper, url, report_part=report_part, cancel_event=cancel_event,
                keeping=keeping,
            )
        elif update_plan is not None:
            story = scraper.download(
                url,
                progress_callback=progress,
                chapters=[(position, position) for position in update_plan.new_positions],
            )
        else:
            story = scraper.download(
                url,
                progress_callback=progress,
                skip_chapters=0 if refetch_spec is not None else initial_skip,
                chapters=refetch_spec if refetch_spec is not None else chapter_spec,
            )
        if stopped_part_way:
            # The scraper caught the stop and returned what it had.
            logger.warning(
                "%s returned a story after being stopped at chapter %d; "
                "not saving it", scraper.site_name, stopped_part_way[0],
            )
            raise DownloadCancelled("Stopped part-way through the story.")

        new_count = len(story.chapters)
        words = story.metadata.get("words", "")
        if not words:
            from .exporters import _count_story_words
            counted = _count_story_words(story)
            words = f"{counted:,}" if counted else "?"
        story_status = story.metadata.get("status", "Unknown")

        if update_path and new_count == 0:
            if on_nothing_new is not None:
                on_nothing_new()
            if brief is not None:
                # The update said this story had new chapters; the site
                # gave none when asked for them.
                status(f'"{brief.name}" had no new chapters after all.')
            else:
                status("\n  Up to date — no new chapters.")
            return True

        routine("")
        routine(f"  Title:    {story.title}")
        routine(f"  Author:   {story.author}")
        if update_path and not refetch_all_update:
            # Stub refetches overlap the existing count — don't double-count.
            total = existing_chapters + new_count - stub_count
            routine(f"  Chapters: {total} ({new_count - stub_count} new)")
        else:
            # Fresh-copies re-download and plain downloads both already
            # have the full chapter count in ``new_count`` — no math.
            total = new_count
            routine(f"  Chapters: {new_count}")
        routine(f"  Words:    {words}")
        routine(f"  Status:   {story_status}")

        if (
            update_path
            and not refetch_all_update
            and not legacy_format
            and existing_chapters_list is not None
        ):
            # refetch_all and legacy-format both already pulled the
            # full story in the initial download — ``story`` is
            # complete, nothing to merge. Otherwise, splice the
            # cached existing chapters with the freshly-downloaded
            # new ones. We use the chapters from the pre-check rather
            # than re-reading the file.
            routine(
                f"\n  Merging {len(existing_chapters_list)} existing "
                f"chapter(s) with {len(story.chapters)} new."
            )
            if update_plan is not None:
                # Each new chapter where the site has it; never merged by
                # number, which would let one replace the book's chapter
                # at the same position.
                story.chapters = chapter_match.apply_plan(
                    existing_chapters_list,
                    {chapter.number: chapter for chapter in story.chapters},
                    update_plan,
                )
            else:
                merged, duplicates = _merge_chapter_lists(
                    existing_chapters_list, story.chapters
                )
                if duplicates:
                    routine(
                        f"  ({duplicates} chapter(s) replaced by "
                        f"re-downloaded versions)"
                    )
                story.chapters = merged

        if refetch_all_update and not series_update and existing_chapters_list:
            # A fresh copy keeps the book's chapters the site no longer
            # has, each after the chapter it followed.
            fresh_count = len(story.chapters)
            story.chapters = chapter_match.keep_taken_down(
                existing_chapters_list, story.chapters,
                titles_from_author=getattr(scraper, "lists_chapters", False),
            )
            if len(story.chapters) > fresh_count:
                kept = _chapters(len(story.chapters) - fresh_count)
                if brief is not None:
                    status(f'"{brief.name}" keeps {kept} the site no longer has.')
                else:
                    status(f"  Kept {kept} the site no longer has.")

        # Never lose a chapter: whatever the update did, everything the
        # book had must be in what is about to be written.
        if update_path is not None and not series_update:
            _refuse_to_lose_chapters(
                existing_chapters_list, story.chapters, book_count_given,
                titles_from_author=getattr(scraper, "lists_chapters", False),
            )

        # Library auto-sort: for fresh downloads only, route into
        # <library>/<fandom>/... based on the story's metadata.
        # Updates stay where they were (update_path already points to
        # the existing file's parent).
        if update_path is None:
            adult_root = _adult_root_override(story, args)
            if adult_root is not None:
                output_dir = adult_root
                output_dir.mkdir(parents=True, exist_ok=True)
            else:
                subdir = _library_subdir_for(story, args)
                if subdir is not None:
                    output_dir = output_dir / subdir
                    output_dir.mkdir(parents=True, exist_ok=True)

        if args.format == "audio":
            from .tts import generate_audiobook

            def audio_progress(current, total, title):
                status(f"  Synthesizing [{current}/{total}] {title}")

            status("\nGenerating audiobook...")
            from .tts import AudiobookCancelled
            try:
                path = generate_audiobook(
                    story, str(output_dir),
                    progress_callback=audio_progress,
                    speech_rate=args.speech_rate,
                    attribution_backend=args.attribution,
                    attribution_model_size=args.attribution_model_size,
                    attribution_llm_config=_llm_config_from_args(args),
                    enabled_tts_providers=_tts_providers_from_args(args),
                    strip_notes=args.strip_notes,
                    hr_as_stars=args.hr_as_stars,
                    chapter_notes=getattr(args, "chapter_notes", DEFAULT_CHAPTER_NOTES),
                    cancel_event=cancel_event,
                )
            except AudiobookCancelled as exc:
                raise DownloadCancelled(str(exc)) from exc
        else:
            exporter = EXPORTERS[args.format]
            export_progress = status
            checking_for_notes = None
            if brief is not None:
                # The AI check can take minutes, which "saving" alone
                # would not explain.
                if _llm_strip_notes_config(args):
                    brief.now("checking for author's notes, then saving")
                else:
                    brief.now("saving")
                export_progress = brief_export_line

                def checking_for_notes(place, chapters):
                    # Which chapter the check is on, and "saving" again
                    # once it is over: the one sentence above sat there
                    # for the whole check.
                    if place is None:
                        brief.now("saving")
                    else:
                        brief.now(f"checking chapter {place} of {chapters} for author's notes")

            try:
                path = exporter(
                    story,
                    str(output_dir),
                    template=args.name,
                    hr_as_stars=args.hr_as_stars,
                    strip_notes=args.strip_notes,
                    # getattr: this shared path is also reached from tests
                    # with hand-built namespaces that predate this option.
                    html_style=getattr(args, "html_style", DEFAULT_HTML_STYLE),
                    chapter_notes=getattr(args, "chapter_notes", DEFAULT_CHAPTER_NOTES),
                    llm_config=_llm_strip_notes_config(args),
                    progress=export_progress,
                    note_progress=checking_for_notes,
                    # Stop during the AI check stops the story, as Stop
                    # between chapters does (see exporters.ExportStopped).
                    should_stop=cancel_event.is_set if cancel_event is not None else None,
                    # An update writes straight to the file it is updating.
                    # Exporting under the templated name first and renaming
                    # afterwards destroyed whatever unrelated book already
                    # sat at that templated name.
                    output_path=update_path,
                )
            except ExportStopped as exc:
                raise DownloadCancelled(str(exc)) from exc

        # Filename preservation on update: the exporter was handed
        # ``update_path`` above, so a hand-renamed file keeps its name
        # without a rename step. The only case where the returned path
        # differs is a requested format change, which deliberately
        # writes beside the original rather than over it.
        if update_path is not None and path != update_path:
            status(
                f"\nThe existing file is {update_path.name}; the requested "
                f"{args.format} export was written alongside it."
            )
        routine(f"\nSaved to: {path}")
        _auto_index_exported(path)
        if on_export is not None:
            on_export(path)
        if brief is not None and series_update:
            had = existing_chapters // MERGED_SERIES_CHAPTERS_PER_PART
            status(
                f'Updated "{brief.name}": {_parts(series_parts)}, '
                f"{max(series_parts - had, 0)} new."
            )
        elif brief is not None:
            status(_brief_ending(
                brief.name, update=update_path is not None, total=total,
                new=new_count - stub_count, refetched_all=refetch_all_update,
                rewritten=legacy_format,
            ))

        if getattr(args, "send_to_kindle", None):
            try:
                from .mailer import SMTPConfigError, send_file

                send_file(args.send_to_kindle, path)
                status(f"Emailed to: {args.send_to_kindle}")
            except SMTPConfigError as exc:
                report_error(f"Could not send: {exc}")
            except (OSError, RuntimeError) as exc:
                logger.debug("Kindle email failed", exc_info=True)
                report_error(f"Email failed: {exc}")

        if getattr(args, "send_to_abs", False) and path.suffix.lower() == ".m4b":
            # Same non-fatal contract as the kindle block — a failed
            # upload never fails the download.
            try:
                from .audiobookshelf import ABSConfigError, upload_file
                from .prefs import Prefs

                upload_file(
                    path, title=story.title, author=story.author,
                    prefs=Prefs(),
                    library_id=getattr(args, "abs_library", None),
                    folder_id=getattr(args, "abs_folder", None),
                )
                status("Uploaded to Audiobookshelf.")
            except ABSConfigError as exc:
                report_error(f"Could not upload to Audiobookshelf: {exc}")
            except (OSError, RuntimeError) as exc:
                logger.debug("Audiobookshelf upload failed", exc_info=True)
                report_error(f"Audiobookshelf upload failed: {exc}")

        if args.clean_cache and story_id is not None:
            scraper.clean_cache(story_id)

        return True

    except (ValueError, FileNotFoundError) as exc:
        report_failure("Error", exc)
        if isinstance(exc, BookCannotTakeUpdate) and on_cannot_update is not None:
            on_cannot_update(exc.why)
        return False
    except StoryNotFoundError as exc:
        report_failure("Error", exc)
        return False
    except AO3LockedError as exc:
        report_failure("Locked", exc)
        return False
    except (WattpadPaidStoryError, WebnovelLockedStoryError) as exc:
        report_failure("Paywalled", exc)
        if on_cannot_update is not None:
            on_cannot_update(_paywall_why(exc))
        return False
    except CloudflareBlockError as exc:
        report_failure("Blocked", exc)
        return False
    except SignInRequiredError as exc:
        report_failure("Members only", exc)
        return False
    except RateLimitError as exc:
        if brief is not None:
            # The advice names command-line options, which mean nothing
            # in the desktop app.
            report_failure("Rate limited", exc)
        else:
            report_error(f"\nRate limited: {exc}")
            report_error("Try increasing --delay-min / --delay-max or wait before retrying.")
        return False
    except ImportError as exc:
        report_failure("Missing dependency", exc)
        return False


def _refuse_to_lose_chapters(book, chapters, book_count, *, titles_from_author: bool = False) -> None:
    """Stop an update, with a ValueError saying why, before it writes a book that would lose any chapter it has. ``book`` is the book's chapters, read from it, or None when it couldn't be read; then all that can be checked is that it doesn't shrink below ``book_count``. ``titles_from_author`` says the site's titles are the author's own (chapter_match.keep_taken_down)."""
    if book is not None:
        lost = chapter_match.dropped(book, chapters, titles_from_author=titles_from_author)
        if lost:
            raise ValueError(
                f"writing it would have lost {_chapters(len(lost))} the book has "
                f'("{lost[0].title or lost[0].heading}"' + (" and others" if len(lost) > 1 else "")
                + "), so it was left as it was"
            )
    elif book_count and len(chapters) < book_count:
        raise ValueError(
            f"the site has {_chapters(len(chapters))}, fewer than the {book_count} "
            "in the book, and the book couldn't be read to keep the others, "
            "so it was left as it was"
        )


def _brief_ending(
    name: str, *, update: bool, total: int, new: int,
    refetched_all: bool, rewritten: bool,
) -> str:
    """The line a brief report ends a saved story with. Counts come from the download itself, not from the update's earlier check, which can be out of date by then."""
    if not update:
        return f'Downloaded "{name}": {_chapters(total)}.'
    if refetched_all:
        return f'Updated "{name}": downloaded all {_chapters(total)} again.'
    if rewritten:
        # The old file could not be read, so every chapter was fetched
        # and how many are new is unknown. The line before says why.
        return f'Updated "{name}": {_chapters(total)}.'
    return f'Updated "{name}": {_chapters(total)}, {new} new.'


def _read_batch_file(path: str) -> list[str]:
    """Read URLs from a batch file, skipping blank lines and comments.

    ``utf-8-sig`` instead of plain ``utf-8`` so Windows Notepad's
    BOM-prefixed UTF-8 saves don't leak ``\\ufeff`` into the first
    URL — the resulting fetch then fails with an opaque
    ``Invalid URL`` from curl_cffi and the user has no way to see
    the invisible character at the head of their first line."""
    urls = []
    batch_path = Path(path)
    if not batch_path.is_file():
        raise FileNotFoundError(f"Batch file not found: {path}")
    with open(batch_path, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                urls.append(line)
    return urls


def _build_search_spec(args: argparse.Namespace):
    """Return (site_label, search_fn, filters) for the chosen --site.

    Each site carries a different flag set; this function maps the
    argparse namespace to the keyword dict that the per-site search
    function expects. Unset filter keys are dropped so we don't pass
    ``None`` through to the downstream URL builders.
    """
    from .search import (
        search_ao3, search_ffn, search_literotica, search_royalroad,
        search_wattpad,
    )

    if args.site == "ao3":
        site_label = "archiveofourown.org"
        filters = {
            "rating": args.rating,
            "language": args.language,
            "complete": args.status,
            "crossover": args.crossover,
            "category": getattr(args, "ao3_category", None),
            "sort": args.sort,
            "fandom": args.fandom,
            "word_count": args.word_count,
            "character": args.character,
            "relationship": args.relationship,
            "freeform": getattr(args, "ao3_freeform", None),
            "warning": getattr(args, "ao3_warning", None),
            "title": getattr(args, "ao3_title", None),
            "creator": getattr(args, "ao3_creator", None),
            "single_chapter": args.single_chapter,
        }
        search_fn = search_ao3
    elif args.site == "royalroad":
        site_label = "royalroad.com"
        filters = {
            "status": args.status,
            "type": getattr(args, "rr_type", None),
            "order_by": getattr(args, "rr_order_by", None),
            "tags": getattr(args, "rr_tags", None),
            "genres": getattr(args, "rr_genres", None),
            "warnings": getattr(args, "rr_warnings", None),
            "min_words": getattr(args, "rr_min_words", None),
            "max_words": getattr(args, "rr_max_words", None),
            "min_pages": getattr(args, "rr_min_pages", None),
            "max_pages": getattr(args, "rr_max_pages", None),
            "min_rating": getattr(args, "rr_min_rating", None),
            "list": getattr(args, "rr_list", None),
        }
        search_fn = search_royalroad
    elif args.site == "literotica":
        _lit_cat = getattr(args, "lit_category", None)
        site_label = (
            "literotica.com (tag browse)" if _lit_cat
            else "literotica.com (keyword search)"
        )
        filters = {"category": _lit_cat}
        search_fn = search_literotica
        if getattr(args, "lit_page", None):
            args.start_page = max(args.start_page, int(args.lit_page))
    elif args.site == "wattpad":
        site_label = "wattpad.com"
        filters = {
            "mature": getattr(args, "wp_mature", None),
            "completed": getattr(args, "wp_completed", None),
        }
        search_fn = search_wattpad
    elif args.site == "erotica":
        from .erotica.search import search_erotica

        scope = getattr(args, "erotica_site", None)
        site_label = (
            f"erotica fan-out ({scope})" if scope
            else "erotica fan-out (all sites)"
        )
        filters = {
            "tags": getattr(args, "tags", None),
            "sites": [scope] if scope else None,
            "category": getattr(args, "lit_category", None),
            "fandom": args.fandom,
            "min_words": args.min_words,
            "sort": args.sort,
        }
        search_fn = search_erotica
    else:
        site_label = "fanfiction.net"
        filters = {
            # Without the fandom mapping, FFN fandom-browse mode was
            # unreachable from the CLI and every --ffn-* fandom-only
            # filter below was silently dropped.
            "fandom": args.fandom,
            "category": getattr(args, "ffn_category", None),
            "rating": args.rating,
            "language": args.language,
            "status": args.status,
            "genre": args.genre,
            "genre2": getattr(args, "genre2", None),
            "exclude_genre": getattr(args, "ffn_exclude_genre", None),
            "min_words": args.min_words,
            "crossover": args.crossover,
            "match": args.match,
            "sort": args.sort,
            "time": getattr(args, "ffn_time", None),
            "characters": getattr(args, "ffn_characters", None),
            "world": getattr(args, "ffn_world", None),
            "exclude_characters": getattr(args, "ffn_exclude_characters", None),
            "exclude_world": getattr(args, "ffn_exclude_world", None),
            "pairing": getattr(args, "ffn_pairing", None),
        }
        search_fn = search_ffn
    filters = {k: v for k, v in filters.items() if v}
    return site_label, search_fn, filters


def _collapse_results(raw_results: list, site: str) -> list:
    """Apply per-site series collapsing. Sites without a series concept
    (FFN, Royal Road, Wattpad) return the raw list unchanged."""
    from .search import (
        collapse_ao3_series, collapse_erotica_series,
        collapse_literotica_series,
    )

    if site == "ao3":
        return collapse_ao3_series(raw_results)
    if site == "literotica":
        return collapse_literotica_series(raw_results)
    if site == "erotica":
        return collapse_erotica_series(raw_results)
    return list(raw_results)


# What a search listing puts in a field it has no value for.
_UNKNOWN_SEARCH_VALUES = (None, "", "?")


def _search_result_details(row: dict, *, with_length: bool = True) -> str:
    """The line under a search result's title: who wrote it, what it is
    and how long, leaving out whatever the site's listing does not say.

    Every field used to be printed whether or not it held anything.
    Royal Road's listing has no author, and no rating for a story too
    few people have rated, so its results read "by  | Fantasy | ... |
    Rated ?", which a screen reader speaks as "by, vertical bar" and
    "rated question mark".
    """
    def known(key: str) -> bool:
        return row.get(key) not in _UNKNOWN_SEARCH_VALUES

    parts = []
    if known("author"):
        parts.append(f"by {row['author']}")
    if known("fandom"):
        parts.append(str(row["fandom"]))
    if with_length:
        if known("words"):
            parts.append(f"{row['words']} words")
        if known("chapters"):
            chapters = str(row["chapters"])
            parts.append(f"{chapters} chapter" if chapters == "1" else f"{chapters} chapters")
        if known("rating"):
            parts.append(f"Rated {row['rating']}")
        if row.get("status") == "Complete":
            parts.append("Complete")
        # Rows from a site whose listing gives a date carry the day the
        # story last changed (what --sort date uses).
        if row.get("updated"):
            parts.append(f"updated {row['updated'][:10]}")
    return " | ".join(parts)


def _print_search_results(results: list, start_idx: int = 1) -> None:
    """Render the search results list the interactive prompt picks from."""
    for i, r in enumerate(results, start=start_idx):
        if r.get("is_series"):
            parts = len(r.get("series_parts") or [])
            print(f"  {i:>2}. {r['title']}  [Series · {parts} part(s) seen]")
            details = _search_result_details(r, with_length=False)
        else:
            # Fan-out rows carry their origin site.
            site_tag = f" [{r['site']}]" if r.get("site") else ""
            print(f"  {i:>2}. {r['title']}{site_tag}")
            details = _search_result_details(r)
        if details:
            print(f"      {details}")
        summary = r.get("summary") or ""
        if summary:
            s = summary if len(summary) <= 120 else summary[:117] + "..."
            print(f"      {s}")
        print()


def _prompt_search_choice(results: list):
    """Prompt for a numeric pick, 'm' for more, or 'q' to quit.

    Returns an integer index (1-based), the string ``"more"``, or
    calls ``sys.exit(0)`` on quit / Ctrl-C — the search loop has no
    fallback path if the user bails out.
    """
    prompt = (
        f"Enter a number (1-{len(results)}) to download, 'm' to load more, "
        f"or 'q' to quit: "
    )
    while True:
        try:
            choice = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print()
            sys.exit(0)
        choice = choice.strip().lower()
        if choice == "q":
            sys.exit(0)
        if choice in ("m", "more"):
            return "more"
        try:
            idx = int(choice)
        except ValueError:
            print("Invalid input. Enter a number, 'm', or 'q'.")
            continue
        if not 1 <= idx <= len(results):
            print(f"Pick a number between 1 and {len(results)}.")
            continue
        return idx


def _download_picked_result(picked: dict, args: argparse.Namespace) -> bool:
    """Download one search-pick (work, series, or multi-part) via the
    appropriate handler. Returns the success flag from that handler."""
    print(f"\nDownloading: {picked['title']}")
    print(f"  {picked['url']}\n")

    if args.format is None:
        args.format = "epub"
    if args.output is None:
        args.output = "."

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    if picked.get("is_series"):
        args.merge_series = True
        if picked.get("parts_only"):
            part_urls = [
                p["url"] for p in (picked.get("series_parts") or [])
                if p.get("url")
            ]
            return _handle_merge_parts(
                picked.get("title") or "Series",
                picked.get("url") or "",
                part_urls,
                args,
                output_dir,
            )
        return _handle_merge_series([picked["url"]], args, output_dir)
    return _download_one(picked["url"], args, output_dir)


def _handle_search(args: argparse.Namespace) -> None:
    """Interactive search mode: search the chosen site, display results, download on pick."""
    from .search import fetch_erotica_until_limit, fetch_until_limit

    site_label, search_fn, filters = _build_search_spec(args)
    # The erotica fan-out needs its own driver: it understands the
    # "page filtered to nothing but the listing continues" signal
    # (SparsePage) that the generic driver would read as end-of-results.
    if args.site == "erotica":
        fetch_until_limit = fetch_erotica_until_limit

    query_desc = args.search if args.search else "(no query — list browse)"
    print(f"Searching {site_label} for: {query_desc}")
    if filters:
        print("Filters: " + ", ".join(f"{k}={v}" for k, v in filters.items()))
    if args.site == "royalroad":
        # A Royal Road list takes a genre and nothing else, and can't be
        # searched by title. Say what this search is not going to use,
        # instead of handing back results that look as if it had.
        from .search import rr_search_notes
        try:
            for note in rr_search_notes(args.search, filters):
                print(note)
        except ValueError:
            # A list or filter Royal Road doesn't have. The search
            # below refuses it and says why.
            pass
    print()

    limit = max(1, int(args.limit))
    try:
        raw_fetched, next_page = fetch_until_limit(
            search_fn, args.search,
            limit=limit, start_page=args.start_page, **filters,
        )
    except (RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    if not raw_fetched:
        print("No results found.")
        sys.exit(0)

    # Keep the raw uncollapsed list so load-more can re-collapse the
    # full set — series parts that cross page boundaries need to see
    # each other to group correctly.
    raw_results = list(raw_fetched)
    results = _collapse_results(raw_results, args.site)
    _print_search_results(results)

    while True:
        picked_n = _prompt_search_choice(results)
        if picked_n == "more":
            try:
                more_raw, next_page = fetch_until_limit(
                    search_fn, args.search,
                    limit=limit, start_page=next_page, **filters,
                )
            except (RuntimeError, ValueError) as exc:
                print(f"Error loading more: {exc}", file=sys.stderr)
                continue
            if not more_raw:
                print("(No more results.)")
                continue
            raw_results.extend(more_raw)
            results = _collapse_results(raw_results, args.site)
            # Reprint the full list so numbering matches the merged view.
            print()
            _print_search_results(results)
            continue

        picked = results[picked_n - 1]
        ok = _download_picked_result(picked, args)
        sys.exit(0 if ok else 1)


def _handle_update_all(args: argparse.Namespace) -> None:
    """Scan a folder for previously-downloaded exports and update each."""
    folder = Path(args.update_all)
    if not folder.is_dir():
        print(f"Error: {folder} is not a directory.", file=sys.stderr)
        sys.exit(1)

    try:
        check_format_deps(args.format)
    except ImportError as exc:
        print(f"Missing dependency: {exc}", file=sys.stderr)
        sys.exit(1)

    iterator = folder.rglob("*") if args.recursive else folder.iterdir()
    files = sorted(
        p for p in iterator
        if p.is_file() and p.suffix.lower() in _FMT_MAP
    )
    if not files:
        where = "recursively in" if args.recursive else "in"
        print(f"No .epub, .html, or .txt files {where} {folder}.")
        sys.exit(0)

    workers = max(1, int(args.probe_workers))
    mode_bits = []
    if args.recursive:
        mode_bits.append("recursive")
    if args.dry_run:
        mode_bits.append("dry-run")
    if args.skip_complete:
        mode_bits.append("skipping Complete/Abandoned")
    else:
        mode_bits.append("probing every status")
    mode_bits.append(f"{workers} probe worker{'s' if workers != 1 else ''}")
    mode = f" ({', '.join(mode_bits)})"
    print(f"Scanning {len(files)} files in {folder}{mode}...\n")

    skipped: list[str] = []

    # Phase 1 (serial, fast): read local state. Anything that can be
    # resolved without a network call — missing source URL, unreadable
    # file, skip-complete — is decided here and never queues a probe.
    probe_queue = []
    for path in files:
        rel = str(path.relative_to(folder)) if args.recursive else path.name

        try:
            url = extract_source_url(path)
        except (ValueError, FileNotFoundError) as exc:
            print(f"  [skip] {rel}: no source URL ({exc})")
            skipped.append(rel)
            continue

        try:
            local = count_chapters(path)
        except (OSError, ValueError) as exc:
            logger.debug("count_chapters failed for %s", path, exc_info=True)
            print(f"  [skip] {rel}: couldn't read ({exc})")
            skipped.append(rel)
            continue

        if local == 0:
            print(f"  [skip] {rel}: local chapter count is 0 (probably not an ficary export)")
            skipped.append(rel)
            continue

        if args.skip_complete:
            try:
                status = extract_status(path)
            except (OSError, ValueError):
                logger.debug("extract_status failed for %s", path, exc_info=True)
                status = ""
            status_lc = status.strip().lower()
            if status_lc.startswith("complete") or status_lc == "abandoned":
                label = status.strip() or "Complete"
                print(f"  [skip] {rel}: marked {label} ({local} chapters)")
                skipped.append(rel)
                continue

        probe_queue.append({"path": path, "rel": rel, "url": url, "local": local})

    exit_code = _run_update_queue(
        probe_queue, args, workers, skipped_count=len(skipped),
        label="Update-all",
    )
    sys.exit(exit_code)


_FMT_MAP = {".epub": "epub", ".html": "html", ".txt": "txt"}


# Consecutive Cloudflare interactive-challenge probe failures on one
# site before its circuit breaker trips. Each failure already stands
# for a full _fetch retry loop's worth of challenge responses, so three
# in a row is ~12-15 challenged requests — a shields-up site, not a
# blip. Kept small because every post-trip probe would cost 10-15 s of
# retries plus a repeated five-line error paragraph.
_CF_BREAKER_THRESHOLD = 3


def _failure_reason(exc: BaseException) -> str:
    """Describe ``exc`` in a way that is never blank.

    The update sweep reports a failed probe as ``probe failed: {exc}``,
    and some exceptions carry no message at all — a bare
    ``raise NotImplementedError`` stringifies to ``""``, so the line
    arrived as "probe failed:" and stopped. That is worse than useless
    read aloud: it says something went wrong and withholds the only
    part that would let anyone act on it. Falling back to the exception
    type at least names the fault.
    """
    text = str(exc).strip()
    return text or type(exc).__name__


def _run_update_queue(
    probe_queue: list[dict],
    args,
    workers: int,
    *,
    skipped_count: int,
    label: str = "Update-all",
    progress=print,
    on_probe_complete=None,
    on_download_complete=None,
    on_cannot_update=None,
    cancel_event: "threading.Event | None" = None,
    probe_guard=None,
    chapters_in_status_bar: bool = False,
    hide_problems_of=None,
    hidden_problems: "list[str] | None" = None,
) -> int:
    """Run the probe + download cycle on a pre-built queue.

    ``probe_queue`` entries need ``path`` (absolute), ``rel`` (display
    name), ``url``, and ``local`` (existing chapter count). Phase 1
    (reading each of those from disk or from the library index) is
    the caller's job; this helper owns Phase 2 (concurrent remote
    probes), Phase 3 (serial downloads), and the summary emission.

    ``progress`` is a one-arg callable that receives each line of
    output. Defaults to ``print`` for CLI use; the GUI passes its own
    callback that marshals onto the main thread.

    ``on_probe_complete`` (optional) is a callable fired with the
    story URL after each *successful* probe — so the GUI can stamp
    ``last_probed`` incrementally rather than in one shot at the end.
    Failures are not reported because the TTL should allow a retry
    on the next update. Runs from inside the probe thread pool, so
    the callback must be thread-safe.

    ``on_cannot_update`` (optional) is called with the story's URL, its
    book's path and the reason in a few words when its download failed
    in a way that repeats while the book is unchanged (see
    :func:`_download_one`), so the caller can leave it out of later
    updates instead of counting it as having new chapters for good.
    Runs on a download worker thread, so it must be thread-safe.

    ``cancel_event`` (optional) is a ``threading.Event`` the caller
    may set to request an early, cooperative abort — worker probes
    short-circuit to a "cancelled" outcome and Phase 3 breaks before
    starting the next story. Used by the GUI's library update so
    stopping it mid-run stops upstream traffic instead of leaving a
    zombie worker grinding for another hour.

    ``probe_guard`` (optional) is a callable taking a site name and
    returning a context manager held around each chapter-count check.
    The launch-time check passes the site's download slot, so its
    checks take turns with downloads instead of doubling the requests
    a site gets. If the guard raises ``DownloadCancelled`` (it was
    waiting and the run was cancelled), the story counts as cancelled.

    What the run is doing goes to :mod:`ficary.activity` as well, for
    the windows' status bars: how many stories have been checked, then
    which story is being updated. ``chapters_in_status_bar`` is for a
    caller that shows that (the GUI's library update): each story's chapter
    by chapter progress and details then stay out of ``progress``,
    which gets one line when the story starts and one when it ends,
    both naming it (see :class:`BriefReport`). The command line leaves
    it off and keeps a line per chapter, its only sign of life.

    ``hide_problems_of`` (optional) is a callable taking a queue entry
    and returning whether its story's problems are to stay out of
    ``progress``. The desktop app passes it for the adult stories while
    Show adult is unticked (Matt, 2026-12-18: "the errors for them
    shouldn't show either. They should be logged but not shown in the
    status window"). Such a story's line when it could not be checked,
    is gone from its site or could not be updated goes to the log file
    only, with whatever the site's code logs as a warning meanwhile; it
    is left out of the lists of names at the end; and a line about a
    whole site (its Cloudflare challenge, what was skipped for it) goes
    the same way when every story of that site here is such a story.
    The counts in the closing line still include them. A story that is
    checked or updated without trouble is reported as any other.
    ``hidden_problems`` (a list, optional) is given the name of each
    story something was held back for, once, so the caller can say how
    many there were.

    A site that serves ``_CF_BREAKER_THRESHOLD`` consecutive Cloudflare
    interactive challenges trips a per-site breaker: its remaining
    probes and queued downloads are skipped for this run (reported as
    aggregate lines, not per-entry), stay unstamped, and retry on the
    next update.

    Returns the exit code: 0 on success, 1 if any story failed.
    """
    from concurrent.futures import ThreadPoolExecutor

    updated: list[str] = []
    up_to_date: list[str] = []
    # ``failed`` is a list of ``(name, reason, relpath, hidden)`` tuples
    # so the end-of-run summary can show *why* each story failed, not
    # just which ones — previously users had to scroll back through the
    # log and re-correlate names with exceptions by hand. The summary
    # names the story; the log gives its file as well. ``hidden`` is
    # whether the story's problems are held back from ``progress`` (see
    # ``hide_problems_of``): counted, and named in the log file only.
    failed: list[tuple[str, str, str, bool]] = []
    would_update: list[tuple[str, int, int]] = []
    # Stories the site answered "not found" for, as ``(name, reason,
    # relpath, hidden)``. Not failures: the copy here is fine, and nothing went
    # wrong on this side. They are asked about again next time, since a
    # site having trouble can say "not found" for a story that is there.
    not_found: list[tuple[str, str, str, bool]] = []
    # Cloudflare-challenge circuit-breaker state per site class, filled
    # in Phase 2 (empty when there's nothing to probe). Phase 3 reads it
    # to suppress downloads against a site that is challenging us.
    breakers: dict[type, dict] = {}

    # Phase 2 (concurrent): remote chapter-count probes.
    #
    # Partition by site class so we can (a) share one scraper per site
    # across every probe, which reuses its curl_cffi HTTP/2 connection
    # and skips the ~300–600 ms TLS handshake after the first request;
    # and (b) honour the site's own ``concurrency`` attribute — FFN
    # captcha-bans on bulk regardless of pacing, so its group must
    # stay at 1 worker even when ``--probe-workers`` is higher. The
    # global ``workers`` value is now an upper cap, not a fan-out count.
    # Stories an earlier check already found new chapters for are not
    # asked about again (Download New Chapters is nothing else), and so
    # get no line here: they are named when they download.
    to_ask = [entry for entry in probe_queue if "remote" not in entry]

    # The stories whose problems stay out of ``progress`` (see
    # ``hide_problems_of``), found once, here. By ``id``: one queue can
    # hold two library folders' stories, whose names and files can match.
    hidden_ids: set[int] = set()
    if hide_problems_of is not None:
        for entry in probe_queue:
            try:
                if hide_problems_of(entry):
                    hidden_ids.add(id(entry))
            except Exception:  # noqa: BLE001 - then it is shown, like any other story's
                logger.debug("hide_problems_of raised", exc_info=True)
    held_back_for: set[int] = set()
    hold_back_lock = threading.Lock()
    # For a line the log file is to have and the status pane is not.
    quiet = {"ui_already_emitted": True}

    def hides(entry) -> bool:
        return id(entry) in hidden_ids

    def hold_back(entry, line: str = "") -> None:
        """Keep a problem of ``entry``'s story out of ``progress``: ``line``, if any, goes to the log file instead, and the story is counted, once, for the caller."""
        if line.strip():
            logger.warning("%s", line.strip(), extra=quiet)
        with hold_back_lock:
            if id(entry) in held_back_for:
                return
            held_back_for.add(id(entry))
        if hidden_problems is not None:
            hidden_problems.append(_story_name(entry))

    # Per-site Cloudflare-challenge circuit breakers, one for every site
    # in the queue, asked about or not, since the downloads look theirs
    # up. An interactive
    # challenge (cf-mitigated: challenge) is served per-site and per-
    # client, so once a site starts challenging us it challenges
    # *every* subsequent request — each further probe just burns its
    # whole retry budget (~10-15 s) and prints the same five-line
    # guidance paragraph. On a 340-story FFN group that's an hour of
    # guaranteed-futile grinding and hundreds of identical error
    # paragraphs through a screen reader. After
    # ``_CF_BREAKER_THRESHOLD`` *consecutive* challenge failures
    # (each already representing a full retry loop's worth of
    # challenge responses), the group stops contacting the site;
    # skipped entries stay unstamped so the next update retries
    # them. The streak resets only on a definitive upstream answer
    # (a count, or story-gone) — neutral failures like timeouts
    # neither feed nor clear it.
    for entry in probe_queue:
        site_cls = _detect_site(entry["url"])
        breakers.setdefault(site_cls, {
            "site": site_cls.site_name,
            "streak": 0, "tripped": False, "skipped": 0,
        })

    # A site every one of whose stories here has its problems held back:
    # what is said about the site as a whole is held back with them.
    hidden_sites: set[str] = set()
    if hidden_ids:
        stories_of_site: dict[str, list[dict]] = {}
        for entry in probe_queue:
            stories_of_site.setdefault(_detect_site(entry["url"]).site_name, []).append(entry)
        hidden_sites = {
            site_name for site_name, entries in stories_of_site.items()
            if all(hides(entry) for entry in entries)
        }

    def say_of_site(site_name: str, line: str) -> None:
        """A line about a whole site's trouble: to ``progress``, or to the log file only when every story of that site here has its problems held back."""
        if site_name in hidden_sites:
            logger.warning("%s", line.strip(), extra=quiet)
        else:
            progress(line)

    if to_ask:
        total = len(to_ask)
        stories = "story" if total == 1 else "stories"
        progress(f"\nChecking {total} {stories} for new chapters...")

        _PROBE_EXPECTED_ERRORS = (
            RateLimitError, CloudflareBlockError, StoryNotFoundError,
            AO3LockedError, ValueError,
        )

        by_site: dict[type, list[dict]] = {}
        for entry in to_ask:
            site_cls = _detect_site(entry["url"])
            by_site.setdefault(site_cls, []).append(entry)

        # Progress output during Phase 2. Without this, a library with
        # 700+ FFN stories goes silent for an hour+ while the serial
        # 6-second-floor probes grind through — the user can't tell
        # whether the app has hung or is just waiting on FFN's rate
        # limit. One line per probe shows liveness and lets them
        # estimate remaining time. Lock-guarded because probe_entry
        # runs inside ThreadPoolExecutor workers.
        probe_progress_lock = threading.Lock()
        completed_count = [0]
        waiting_count = [0]
        checking = activity.Job(_checking_sentence(0, total, 0))

        def count_checked(entry) -> None:
            """Count ``entry`` as checked, and say so in the status bar. The caller holds ``probe_progress_lock``."""
            completed_count[0] += 1
            remote = entry.get("remote")
            if isinstance(remote, int) and remote > entry["local"]:
                waiting_count[0] += 1
            checking.say(_checking_sentence(completed_count[0], total, waiting_count[0]))

        def check_line(entry, outcome: str) -> str:
            return f'  {completed_count[0]} of {total}: "{_story_name(entry)}", {outcome}'

        def probe_entry(scraper, entry, breaker):
            # Caller-requested abort: drop out before the HTTP call so
            # a stopped library update doesn't keep hammering upstream.
            if cancel_event is not None and cancel_event.is_set():
                entry["error"] = "cancelled"
                entry["cancelled"] = True
                with probe_progress_lock:
                    count_checked(entry)
                return
            # ``probe_answered`` = we got a definitive answer from upstream,
            # whether the story exists (chapter count) or is confirmed gone
            # (StoryNotFoundError). Both deserve a ``last_probed`` stamp so
            # TTL can suppress the next probe. Transient failures (rate
            # limit, Cloudflare block, timeout) do *not* answer the
            # question and must stay unstamped so the retry happens.
            probe_answered = False
            # Site breaker tripped: don't contact the site, don't print a
            # per-entry line (the trip notice + group summary cover it),
            # don't stamp — the unstamped TTL retries these next update.
            with probe_progress_lock:
                if breaker["tripped"]:
                    entry["cf_skipped"] = True
                    count_checked(entry)
                    breaker["skipped"] += 1
                    return
            remote_count: int | None = None
            try:
                with (
                    probe_guard(scraper.site_name) if probe_guard is not None
                    else contextlib.nullcontext()
                ):
                    # What the site's code logs as a warning meanwhile
                    # stays out of the status pane for a story whose
                    # problems are held back.
                    with problems_for_the_log_only(hides(entry)):
                        entry["remote"] = _probe_for_update(scraper, entry)
                remote_count = entry["remote"]
                outcome = _check_verdict(
                    entry["local"], entry["remote"], in_parts=_is_merged_series(entry),
                    site_count=entry.get("site_count"),
                )
                probe_answered = True
            except DownloadCancelled:
                # The guard gave up waiting for its turn: the run was
                # cancelled. Nothing was asked of the site.
                entry["error"] = "cancelled"
                entry["cancelled"] = True
                with probe_progress_lock:
                    count_checked(entry)
                return
            except StoryNotFoundError as exc:
                entry["error"] = exc
                entry["upstream_missing"] = True
                outcome = f"gone from the site: {exc}"
                probe_answered = True
            except _PROBE_EXPECTED_ERRORS as exc:
                entry["error"] = exc
                outcome = f"could not be checked: {_failure_reason(exc)}"
            except (OSError, RuntimeError) as exc:
                logger.debug("Chapter-count probe failed", exc_info=True)
                entry["error"] = exc
                outcome = f"could not be checked: {_failure_reason(exc)}"
            except Exception as exc:  # noqa: BLE001 - one story's failure, and the rest are still checked
                # Anything else a site's code raises. It used to leave
                # this function and end the whole run: one refused
                # request left a library update saying "Update failed",
                # with no summary and the rest of the folder unchecked
                # (xmlrpc's ProtocolError from The Mousepad, Matt's log,
                # 2026-12-18). The traceback goes to the log file, which
                # says where it was raised; the story's line says what.
                logger.warning(
                    "Checking %s for new chapters raised an error of a kind no site's code is expected to raise",
                    entry["rel"], exc_info=True, extra=quiet,
                )
                entry["error"] = exc
                detail = str(exc).strip()
                outcome = "could not be checked: " + (
                    f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__
                )
            with probe_progress_lock:
                count_checked(entry)
                line = check_line(entry, outcome)
                if "error" in entry and hides(entry):
                    hold_back(entry, line)
                else:
                    progress(line)
                if probe_answered:
                    breaker["streak"] = 0
                elif isinstance(entry.get("error"), CloudflareChallengeError):
                    breaker["streak"] += 1
                    if (
                        breaker["streak"] >= _CF_BREAKER_THRESHOLD
                        and not breaker["tripped"]
                    ):
                        breaker["tripped"] = True
                        say_of_site(
                            breaker["site"],
                            f"  {breaker['site']}: Cloudflare interactive "
                            f"challenge on {breaker['streak']} consecutive "
                            "probes — skipping this site's remaining probes; "
                            "they'll retry on the next update. (See the "
                            "first failure above for cookie / --cf-solve "
                            "options.)"
                        )
            # Fire the completion callback *outside* the progress lock
            # so the GUI's stamp-flush disk I/O doesn't block other
            # probe workers from reporting their own progress lines.
            if probe_answered and on_probe_complete is not None:
                try:
                    on_probe_complete(entry["url"], remote_count)
                except Exception:  # pragma: no cover — callback is best-effort
                    logger.debug(
                        "on_probe_complete callback raised", exc_info=True,
                    )

        def run_site_group(site_cls, entries):
            scraper = _build_scraper(entries[0]["url"], args)
            breaker = breakers[site_cls]
            site_workers = max(1, min(workers, scraper.concurrency))
            progress(
                f"  Checking {len(entries)} {site_display_name(site_cls.site_name)} "
                f"stor{'y' if len(entries) == 1 else 'ies'}, "
                f"{site_workers} at a time..."
            )
            with ThreadPoolExecutor(
                max_workers=site_workers,
                thread_name_prefix=f"probe-{site_cls.site_name}",
            ) as pool:
                for _ in pool.map(
                    lambda e: probe_entry(scraper, e, breaker), entries,
                ):
                    pass
            if breaker["skipped"]:
                say_of_site(
                    breaker["site"],
                    f"  {breaker['site']}: skipped {breaker['skipped']} "
                    "remaining probe(s) without contacting the site.",
                )

        # The status bar's sentence ends with the checking, however it
        # ends: a sentence left behind says something is still going on.
        with checking:
            if len(by_site) == 1:
                cls, entries = next(iter(by_site.items()))
                run_site_group(cls, entries)
            else:
                # Run every site group in parallel so a slow-rate-limited
                # group (e.g. FFN, serialised) doesn't gate the others.
                with ThreadPoolExecutor(
                    max_workers=len(by_site),
                    thread_name_prefix="probe-site",
                ) as outer:
                    site_futures = [
                        outer.submit(run_site_group, cls, entries)
                        for cls, entries in by_site.items()
                    ]
                    for fut in site_futures:
                        fut.result()
        progress("")

    # Phase 3 (per-site fan-out): partition the downloadable entries
    # by site and hand each one to the shared ``DownloadQueues``
    # worker for that site. Same-site jobs still run serially behind
    # the scraper's rate-limit floor; different sites run in parallel
    # so a 700-story FFN sweep doesn't gate the AO3 entries behind
    # it. The queue is a process-wide singleton shared with the
    # manual GUI downloads — a user clicking Download on an AO3 URL
    # mid-sweep queues behind this run's AO3 jobs rather than
    # running in parallel and tripping AO3's rate limit.
    from concurrent.futures import FIRST_COMPLETED, wait

    total = len(probe_queue)
    cancelled = False
    result_lock = threading.Lock()
    # Stories this run started downloading and has not finished with.
    # A cancel waits for this to reach nought before the summary, so no
    # story is still running, and posting chapter lines, after the run
    # has said it was cancelled. Read and changed under ``result_lock``;
    # ``no_story_running`` is notified whenever it drops.
    stories_running = [0]
    no_story_running = threading.Condition(result_lock)
    # Stories stopped part-way by a cancel. Their files are unchanged.
    stopped: list[str] = []

    # Classify up front: entries that don't need a download (errors,
    # already up to date, dry-run) emit their progress lines
    # immediately and drop out of the queue fan-out.
    #
    # ``failed`` carries ``(relpath, reason)`` tuples so the end-of-run
    # summary can surface what actually went wrong instead of just a
    # list of names the user has to re-correlate with the scrollback.
    downloadable: list[dict] = []
    # Breaker-skipped work, aggregated per site name. One summary line
    # per site replaces a per-entry line (and a per-entry repeat of the
    # challenge guidance paragraph) for what can be hundreds of entries.
    cf_skipped_probes: dict[str, int] = {}
    cf_skipped_downloads: dict[str, int] = {}
    #
    # Nothing is said here about each story: its line from the checking
    # above already gave its answer, and saying it again, numbered
    # differently from the downloads below, doubled the lines to wade
    # through.
    for entry in probe_queue:
        name = _story_name(entry)
        if entry.get("cancelled"):
            # A sweep stopped during probing has checked nothing. Record
            # it, or the summary reports "complete — 0 updated, 0 up to
            # date", which reads as "your library is current".
            cancelled = True
            continue
        if entry.get("cf_skipped"):
            site = _detect_site(entry["url"]).site_name
            cf_skipped_probes[site] = cf_skipped_probes.get(site, 0) + 1
            if hides(entry):
                hold_back(entry)
            continue
        if entry.get("upstream_missing"):
            not_found.append((name, str(entry["error"]), entry["rel"], hides(entry)))
            continue
        if "error" in entry:
            failed.append((name, f"could not be checked: {entry['error']}", entry["rel"], hides(entry)))
            continue

        local = entry["local"]
        remote = entry["remote"]
        if remote <= local:
            up_to_date.append(name)
            continue

        if args.dry_run:
            would_update.append((name, local, remote))
            continue

        # A tripped breaker means the site is challenging every request
        # right now — a download would grind through the same doomed
        # retry loops per chapter. Skip it; the story stays pending in
        # the index (or unstamped), so the next update picks it up.
        site_cls = _detect_site(entry["url"])
        if breakers[site_cls]["tripped"]:
            cf_skipped_downloads[site_cls.site_name] = (
                cf_skipped_downloads.get(site_cls.site_name, 0) + 1
            )
            if hides(entry):
                hold_back(entry)
            continue

        downloadable.append(entry)

    for site in sorted(set(cf_skipped_probes) | set(cf_skipped_downloads)):
        probes = cf_skipped_probes.get(site, 0)
        downloads = cf_skipped_downloads.get(site, 0)
        parts = []
        if probes:
            parts.append(f"{probes} probe(s)")
        if downloads:
            parts.append(f"{downloads} queued download(s)")
        say_of_site(
            site,
            f"{site_display_name(site)}: skipped {' and '.join(parts)} — site is behind a "
            "Cloudflare interactive challenge; run the update again later.",
        )

    download_total = len(downloadable)
    started_count = [0]

    def say_failure(entry, name: str, reason: str) -> None:
        if chapters_in_status_bar:
            line = f'Could not update "{name}": {reason}'
        else:
            line = f"  Download failed: {reason}"
        if hides(entry):
            hold_back(entry, line)
        else:
            progress(line)

    def run_entry(entry):
        """Download one story. Runs on a ``dlq-<site>`` worker thread
        so the GUI's ``_log`` helpers auto-prefix output with
        ``[<site>] ``. Exits promptly on cancel-event so a stopped
        library update doesn't keep hammering upstream."""
        # Checked and counted in one go, under the lock the cancel path
        # reads the count under: a story either sees the cancel and
        # never starts, or is counted before the cancel path looks.
        with result_lock:
            if cancel_event is not None and cancel_event.is_set():
                return
            stories_running[0] += 1
        try:
            _run_entry_counted(entry)
        finally:
            with result_lock:
                stories_running[0] -= 1
                no_story_running.notify_all()

    def _run_entry_counted(entry):
        name = _story_name(entry)
        with result_lock:
            started_count[0] += 1
            position = started_count[0]
        doing = f'Updating {position} of {download_total}: "{name}"'
        # Its sentence in the status bar goes when the story is done,
        # however it ends.
        with activity.Job(f"{doing}.") as story_job:
            update_story(entry, name=name, doing=doing, story_job=story_job)

    def update_story(entry, *, name, doing, story_job):
        local = entry["local"]
        remote = entry["remote"]
        new_count = remote - local
        if _is_merged_series(entry):
            plan = _new_parts(new_count // MERGED_SERIES_CHAPTERS_PER_PART)
        else:
            plan = _new_chapters(new_count)
        if getattr(args, "refetch_all", False):
            plan += ", downloading every chapter again"
        progress(f"{doing}, {plan}.")
        path = entry["path"]
        # Clone args so concurrent sites don't race on the shared
        # namespace's ``format``/``output`` fields. Only those two
        # scalars are mutated today, but this runs on parallel
        # per-site worker threads, so deep-copy to stay safe if a
        # future callee ever mutates a shared mutable args field.
        per_args = copy.deepcopy(args)
        per_args.format = _FMT_MAP.get(path.suffix.lower(), "epub")
        per_args.output = str(path.parent)
        ok = False
        failure_reason: str | None = None
        # Passed only when asked for, so the command line calls
        # _download_one exactly as before.
        brief_report = {}
        if chapters_in_status_bar:
            brief_report["brief"] = BriefReport(
                name, lambda now: story_job.say(f"{doing}, {now}."),
            )
        # Set when the site had no chapters past the book's after all.
        nothing_new: list[bool] = []
        # Set when it failed in a way that repeats while the book is unchanged.
        cannot_update: list[str] = []
        # A story whose problems are held back: why it failed goes to
        # the log file and not to ``progress``. Passed only then, as
        # ``brief`` is, so every other call is exactly as it was.
        hidden = hides(entry)
        if hidden:
            brief_report["problems_to_the_log_only"] = True
        try:
            # What the site's code logs as a warning meanwhile stays out
            # of the status pane for such a story.
            with problems_for_the_log_only(hidden):
                ok = _download_one(
                    entry["url"], per_args, Path(per_args.output),
                    update_path=path, existing_chapters=local,
                    status_callback=progress,
                    cancel_event=cancel_event,
                    on_nothing_new=lambda: nothing_new.append(True),
                    on_cannot_update=cannot_update.append,
                    **brief_report,
                )
            if not ok:
                # _download_one said why where the user is reading; a
                # brief report also keeps the reason for the list of
                # failures at the end.
                brief = brief_report.get("brief")
                failure_reason = (
                    brief.failure if brief is not None and brief.failure
                    else "download failed (see log above)"
                )
        except KeyboardInterrupt:
            # Re-raise so the outer wait loop sees the cancel.
            raise
        except DownloadCancelled:
            if chapters_in_status_bar:
                progress(
                    f'Stopped part-way through "{name}"; its file was not '
                    "changed. The next update carries on with it."
                )
            else:
                progress(
                    "  Stopped part-way through this story; its file was not "
                    "changed. The next update carries on with it."
                )
            with result_lock:
                stopped.append(name)
            return
        except Exception as exc:
            if isinstance(exc, OSError):
                # Raw OSErrors here have been Windows handle races we
                # couldn't localise from user reports ("[WinError 6]
                # The handle is invalid"). Log the traceback at WARNING
                # so it reaches the log file at the default level, and
                # name the raise site in the visible status line so the
                # report itself pinpoints it.
                import traceback
                logger.warning("Phase 3 download raised", exc_info=True, extra=quiet if hidden else None)
                frames = traceback.extract_tb(exc.__traceback__)
                site = (
                    f" (at {frames[-1].filename}:{frames[-1].lineno}"
                    f" in {frames[-1].name})" if frames else ""
                )
                say_failure(entry, name, f"{exc}{site}")
            else:
                logger.debug("Phase 3 download raised", exc_info=True)
                say_failure(entry, name, str(exc))
            failure_reason = f"{type(exc).__name__}: {exc}"
        if ok and nothing_new:
            # The count that said this story had new chapters is wrong now
            # (Royal Road authors take chapters down, for one). Kept, it
            # marked the story as waiting for good: a waiting story is
            # never asked about again, and every update found nothing.
            # Recording the check with no count clears it, and the next
            # scheduled check takes the site's count afresh.
            if on_probe_complete is not None:
                try:
                    on_probe_complete(entry["url"], None)
                except Exception:  # pragma: no cover - the callback is best-effort
                    logger.debug("on_probe_complete callback raised", exc_info=True)
            with result_lock:
                up_to_date.append(name)
            return
        with result_lock:
            if ok:
                updated.append(name)
            else:
                failed.append((name, failure_reason or "unknown failure", entry["rel"], hidden))
        if not ok and hidden:
            # Counted for the caller; why it failed is in the log file.
            hold_back(entry)
        if not ok and cannot_update and on_cannot_update is not None:
            try:
                on_cannot_update(entry["url"], path, cannot_update[0])
            except Exception:  # noqa: BLE001 - the failure is reported either way
                logger.debug("on_cannot_update callback raised", exc_info=True)
        # Library-update hands us a callback here that re-hashes the
        # freshly-written file and persists the list to the library
        # index — that way ``--scan-edits`` always has a current
        # baseline without the user having to re-run ``--populate-hashes``.
        # Failures in the callback mustn't fail the download (the file
        # is already on disk and the user wants the download counted
        # as successful); the callback itself is responsible for
        # logging its own errors.
        if ok and on_download_complete is not None:
            try:
                on_download_complete(entry["url"], path)
            except Exception:
                logger.debug(
                    "on_download_complete callback raised for %s",
                    entry["url"], exc_info=True,
                )

    from .sites import canonical_url

    from .download_queue import owns as _owns

    futures = []
    # The futures this run queued itself, as opposed to ones it joined.
    # Only these may be cancelled.
    own_futures = set()
    for entry in downloadable:
        site_cls = _detect_site(entry["url"])
        site_name = getattr(site_cls, "site_name", "unknown")
        # Single-flight on the canonical URL: if the same story is
        # already queued (e.g. a manual GUI download of a story this
        # bulk update also picked up), join that job instead of
        # double-fetching it.
        job = (lambda e=entry: run_entry(e))
        fut = DownloadQueues.enqueue(
            site_name, job,
            dedupe_key=canonical_url(entry["url"]) or entry["url"],
        )
        futures.append(fut)
        if _owns(fut, job):
            own_futures.add(fut)

    def cancel_queued():
        """Drop this run's downloads that have not started. A joined
        download belongs to whoever queued it and is left alone."""
        for queued in pending:
            if queued in own_futures:
                queued.cancel()

    def wait_for_running_story():
        """Wait until the story this run is downloading, if any, has
        stopped. It stops at its next chapter, which is seconds away
        unless the site is slow to answer."""
        with result_lock:
            if stories_running[0] == 0:
                return
        progress(
            "Waiting for the story being downloaded to stop at the end "
            "of its current chapter..."
        )
        with result_lock:
            no_story_running.wait_for(lambda: stories_running[0] == 0)

    # Drain the futures with periodic cancel-event checks. ``wait``
    # with a timeout lets us surface a cancel even when the longest
    # in-flight download (FFN's 6s-per-chapter pacing on a 100-
    # chapter story) is still grinding. On a cancel, this run's queued
    # jobs are dropped, and the story being downloaded stops at its next
    # chapter (``_download_one`` checks the event after each one); the
    # summary waits for that, so nothing is still running once it says
    # the run was cancelled.
    pending = set(futures)
    try:
        while pending:
            if cancel_event is not None and cancel_event.is_set():
                cancel_queued()
                progress(f"\n{label} cancelled by user.")
                cancelled = True
                wait_for_running_story()
                break
            done, pending = wait(
                pending, timeout=0.5, return_when=FIRST_COMPLETED,
            )
            for fut in done:
                try:
                    fut.result()
                except KeyboardInterrupt:
                    progress("\nCancelled.")
                    cancelled = True
                    cancel_queued()
                    pending = set()
                    break
                except Exception:
                    logger.exception("queued update-all job raised")
    finally:
        # If we exit the wait loop with futures still outstanding
        # (unexpected), don't leave them orphaned on the queue —
        # cancel pending, let running ones finish naturally.
        cancel_queued()
    # A cancel that lands during the last story stops it before the loop
    # above looks at the event again, so the loop can end without having
    # seen it. The run was still cancelled, and must not be summed up
    # as complete.
    if cancel_event is not None and cancel_event.is_set():
        cancelled = True

    progress(f"\n{'='*60}")
    not_found_note = (
        f", {len(not_found)} not found on the site" if not_found else ""
    )
    if args.dry_run:
        progress(
            f"Dry run — would update {len(would_update)}, "
            f"{len(up_to_date)} up to date, {len(failed)} failed"
            f"{not_found_note}, {skipped_count} skipped."
        )
        if would_update:
            progress("Would update:")
            for name, local, remote in would_update:
                progress(f"  {name}  ({local} -> {remote})")
    else:
        # Say so when the run was cut short. The counts below describe
        # what was reached, not the whole library, and reporting a
        # cancelled sweep as "complete" invites the user to believe
        # everything was checked.
        headline = f"{label} cancelled" if cancelled else f"{label} complete"
        stopped_note = (
            f", {len(stopped)} stopped part-way" if stopped else ""
        )
        outcome = (
            f"{headline} — {len(updated)} updated, "
            f"{len(up_to_date)} up to date, {len(failed)} failed"
            f"{not_found_note}, {skipped_count} skipped{stopped_note}."
        )
        progress(outcome)
        activity.finished(outcome)
        if cancelled:
            remaining = total - (
                len(updated) + len(up_to_date) + len(failed) + skipped_count
                + len(stopped) + len(not_found)
            )
            if remaining > 0:
                stories = "story" if total == 1 else "stories"
                were = "was" if remaining == 1 else "were"
                progress(
                    f"{remaining} of {total} {stories} {were} not checked. "
                    "Run the update again to carry on."
                )
    for site in sorted(set(cf_skipped_probes) | set(cf_skipped_downloads)):
        probes = cf_skipped_probes.get(site, 0)
        downloads = cf_skipped_downloads.get(site, 0)
        say_of_site(
            site,
            f"{site_display_name(site)}: {probes} probe(s) and {downloads} download(s) "
            "skipped (Cloudflare challenge) — they'll retry on the "
            "next update.",
        )
    # The stories whose problems are held back are in the counts above
    # and in the log file below, and not in these lists of names.
    failed_to_list = [item for item in failed if not item[3]]
    if failed_to_list:
        progress("Failed:")
        for name, reason, _relpath, _hidden in failed_to_list:
            progress(f"  {name}")
            progress(f"    → {reason}")
    not_found_to_list = [item for item in not_found if not item[3]]
    if not_found_to_list:
        progress(
            "Not found on the site. The copies here are kept, and the "
            "next update asks again in case the site was only having "
            "trouble:"
        )
        for name, _reason, _relpath, _hidden in not_found_to_list:
            progress(f"  {name}")
    # The whole run so far has spoken only through ``progress``, which
    # the GUI's library update points at a status pane and nowhere else,
    # so the record of which stories failed and why died with the pane.
    # Someone asking "a few of those failed, which ones?" afterwards had
    # nothing to read. Counts and failures go to the log as well.
    logger.info(
        "%s: %d updated, %d up to date, %d failed, %d not found on the site, %d skipped.",
        label, len(updated), len(up_to_date), len(failed), len(not_found), skipped_count,
    )
    for _name, reason, relpath, hidden in failed:
        logger.warning("%s failed: %s", relpath, reason, extra=quiet if hidden else None)
    for _name, reason, relpath, hidden in not_found:
        logger.info("%s is not on the site any more: %s", relpath, reason, extra=quiet if hidden else None)
    progress('='*60)
    return 0 if not failed else 1


def _handle_scan_library(args: argparse.Namespace) -> None:
    """Scan a directory, record findings in the library index."""
    from .library.scanner import scan

    root = Path(args.scan_library)
    if not root.is_dir():
        print(f"Error: {root} is not a directory.", file=sys.stderr)
        sys.exit(1)

    print(f"Scanning {root}...")
    # Library scans always recurse — a library is by definition a tree.
    # The --recursive flag is kept only for --update-all's existing
    # per-folder semantics.
    result = scan(
        root,
        recursive=True,
        clear_existing=args.clear_library,
        abandoned_after_days=getattr(args, "abandoned_after_days", None),
    )
    print(
        f"Scanned {result.total_files} file(s): "
        f"{result.identified_via_url} tracked by URL, "
        f"{result.ambiguous} indexed-only (no embedded URL — run "
        f"--review-library to resolve), "
        f"{result.errors} error(s)."
    )
    if result.newly_abandoned:
        print(
            f"Marked {result.newly_abandoned} WIP(s) as abandoned "
            f"(no update on their site in over {result.abandoned_after_days} days). "
            "--list-abandoned to review, --revive-abandoned URL to undo."
        )
    if result.duplicates:
        print(
            f"{result.duplicates} file(s) share a source URL with another "
            "copy on disk. The index tracks a primary path per story and "
            "records the extras in `duplicate_relpaths`; review and delete "
            "the copy you don't want."
        )
        _print_duplicate_pairs(result.root)
    if result.error_files:
        print("Errors:")
        for path, msg in result.error_files[:20]:
            try:
                rel = path.relative_to(root.resolve())
            except ValueError:
                rel = path
            print(f"  {rel}: {msg}")
        if len(result.error_files) > 20:
            print(f"  ... and {len(result.error_files) - 20} more")
    sys.exit(0 if result.errors == 0 else 1)


# How many duplicate pairs to print inline before falling back to
# "… and N more" to keep a 800-file library scan's output readable.
_MAX_INLINE_DUPLICATE_PAIRS = 20


def _print_duplicate_pairs(root: Path) -> None:
    """Print ``primary -> duplicate`` pairs for the library at ``root``.

    Reads from the on-disk index rather than the scan result because
    the scanner doesn't keep a per-entry log — the index is where the
    ``duplicate_relpaths`` list was written, so that's where we read
    it back from.
    """
    from .library.index import LibraryIndex

    idx = LibraryIndex.load()
    printed = 0
    total = 0
    for url, entry in idx.stories_in(root.resolve()):
        dupes = entry.get("duplicate_relpaths") or []
        if not dupes:
            continue
        primary = entry.get("relpath") or "(unknown)"
        for dup in dupes:
            total += 1
            if printed < _MAX_INLINE_DUPLICATE_PAIRS:
                print(f"  {primary}  <->  {dup}")
                printed += 1
    remaining = total - printed
    if remaining > 0:
        print(f"  ... and {remaining} more")


def _handle_review_library(args: argparse.Namespace) -> None:
    """Interactive TUI for promoting untrackable library entries."""
    from .library.index import LibraryIndex
    from .library.review import promote_untrackable, untrackable_for_root

    root = Path(args.review_library)
    if not root.is_dir():
        print(f"Error: {root} is not a directory.", file=sys.stderr)
        sys.exit(1)
    root_resolved = root.resolve()

    idx = LibraryIndex.load()
    untrackable = untrackable_for_root(idx, root_resolved)
    if not untrackable:
        print(
            f"No untrackable files for {root_resolved}. "
            "(Either everything is identified, or --scan-library hasn't run.)"
        )
        sys.exit(0)

    print(
        f"{len(untrackable)} untrackable file(s) in {root_resolved}.\n"
        "For each, enter a source URL to promote it (blank to skip, "
        "'q' to quit the review).\n"
    )

    promoted = 0
    skipped = 0
    for i, entry in enumerate(untrackable, 1):
        rel = entry.get("relpath") or "(unknown path)"
        title = entry.get("title") or "(unknown title)"
        author = entry.get("author") or "(unknown author)"
        reason = entry.get("reason") or ""
        print(f"[{i}/{len(untrackable)}] {rel}")
        print(f"  Title:  {title}")
        print(f"  Author: {author}")
        if reason:
            print(f"  Note:   {reason}")
        try:
            answer = input("  URL: ").strip()
        except EOFError:
            print("\nCancelled.")
            break
        if answer.lower() == "q":
            print("Stopping review.")
            break
        if not answer:
            print("  (skipped)\n")
            skipped += 1
            continue
        result = promote_untrackable(
            idx, root_resolved, rel, answer, save=False,
        )
        if result.ok:
            print(f"  ✓ Matched {result.adapter} — promoted.\n")
            promoted += 1
        else:
            print(f"  ✗ {result.message}\n")
            skipped += 1

    if promoted:
        idx.save()
    print(
        f"\nReview complete: {promoted} promoted, {skipped} skipped, "
        f"{len(untrackable) - promoted - skipped} not shown."
    )
    sys.exit(0)


def _handle_library_doctor(args: argparse.Namespace) -> None:
    """Diagnose (and optionally heal) drift between the library index
    and the files on disk. Read-only unless ``--heal`` is passed."""
    from .library import check_integrity, heal
    from .library.backup import snapshot_before
    from .library.index import LibraryIndex

    root = Path(args.library_doctor)
    if not root.is_dir():
        print(f"Error: {root} is not a directory.", file=sys.stderr)
        sys.exit(1)
    root_resolved = root.resolve()

    idx = LibraryIndex.load()
    report = check_integrity(root_resolved, idx)
    print(report.summary())

    if report.is_clean():
        sys.exit(0)

    drop_missing = args.heal_drop_missing or args.heal_all
    prune_stale = args.heal_prune_stale or args.heal_all
    any_heal = args.heal or args.heal_all or drop_missing or prune_stale
    if not any_heal:
        print(
            "\nRun again with --heal for the safe fixes (index orphan "
            "files, refresh stat cache); add --heal-drop-missing / "
            "--heal-prune-stale (or --heal-all) for the fixes that "
            "remove index entries.",
        )
        # Exit non-zero so shell callers can detect drift programmatically.
        sys.exit(2)

    destructive = drop_missing or prune_stale
    backup_path = None
    if destructive:
        # Take a snapshot before mutating the index so a misdiagnosed
        # heal can be rolled back with --doctor-restore-last (or
        # --restore-index). snapshot_before logs at INFO with the
        # operation label so the operator can map the backup back to
        # the user action that triggered it.
        backup_path = snapshot_before(f"--heal on {root_resolved}", idx.path)

    result = heal(
        root_resolved,
        idx,
        report,
        drop_missing=drop_missing,
        refresh_drift=True,
        prune_untrackable=prune_stale,
        prune_duplicates=prune_stale,
        scan_orphans=True,
    )
    idx.save()
    print("\n" + result.summary())
    if destructive:
        from .heal_manifest import HealManifest, write_manifest
        dropped = (
            getattr(result, "removed_missing", 0)
            + getattr(result, "removed_stale_untrackable", 0)
            + getattr(result, "removed_stale_duplicates", 0)
        )
        manifest_path = write_manifest(HealManifest(
            label=f"--library-doctor heal on {root_resolved}",
            index_snapshot=str(backup_path) if backup_path else None,
            dropped_index_entries=int(dropped or 0),
        ))
        print(f"(Pre-heal backup: {backup_path}; manifest: {manifest_path};"
              " undo with --doctor-restore-last)")
    else:
        print(
            "\nSafe fixes applied. Fixes that remove index entries were "
            "NOT (--heal-drop-missing / --heal-prune-stale, or "
            "--heal-all, to opt in)."
        )
    sys.exit(0)


def _handle_library_stats(args: argparse.Namespace) -> None:
    """Print a one-paragraph summary of DIR's library: totals, per-site
    and per-status counts, top fandoms, and freshness breakdown."""
    from .library import compute_stats
    from .library.index import LibraryIndex

    root = Path(args.library_stats)
    if not root.is_dir():
        print(f"Error: {root} is not a directory.", file=sys.stderr)
        sys.exit(1)
    root_resolved = root.resolve()

    idx = LibraryIndex.load()
    stats = compute_stats(root_resolved, idx)
    if stats.total_stories == 0 and stats.untrackable_files == 0:
        print(
            f"No stories indexed for {root_resolved}. "
            "Run --scan-library first.",
        )
        sys.exit(0)
    print(stats.summary())
    sys.exit(0)


def _handle_library_find(args: argparse.Namespace) -> None:
    """Search the library index for stories matching a query."""
    from .library import search_index
    from .library.index import LibraryIndex

    if not args.library_find.strip():
        print("Error: --library-find query must not be empty.", file=sys.stderr)
        sys.exit(1)

    idx = LibraryIndex.load()
    if args.library_dir:
        root = Path(args.library_dir)
        if not root.is_dir():
            print(
                f"Error: {root} is not a directory.",
                file=sys.stderr,
            )
            sys.exit(1)
        roots: list[Path] | None = [root.resolve()]
    else:
        roots = None  # all indexed libraries

    matches = search_index(idx, args.library_find, roots=roots)
    if not matches:
        print(f"No stories match {args.library_find!r}.")
        sys.exit(1)

    # Group the matches by library root so the output reads the way
    # users think of their libraries ("show me the hits in library X").
    # ``search_index`` already returns matches in per-root order, but
    # we track the boundary explicitly so the header only prints once
    # per root.
    last_root: Path | None = None
    for m in matches:
        if m.root != last_root:
            if last_root is not None:
                print()
            print(f"Library: {m.root}")
            last_root = m.root
        fandoms = ", ".join(m.fandoms) or "(no fandom)"
        status = m.entry.get("status") or "?"
        chapters = m.entry.get("chapter_count") or "?"
        print(f"  {m.title or '(no title)'} — {m.author or '(no author)'}")
        print(f"    {fandoms}  |  {status}  |  {chapters} chapter(s)")
        print(f"    {m.relpath or '(unknown path)'}")
        print(f"    {m.url}")

    print(f"\n{len(matches)} match(es).")
    sys.exit(0)


_FIND_MIRRORS_ALL_SENTINEL = "ALL"
"""Argparse ``const=`` value when ``--find-mirrors`` is given without
an argument. Any string would work; ``"ALL"`` is chosen as a visible
self-documenting marker so a CLI invocation logged somewhere is
readable without having to reach for the source. Users who happen
to have a directory literally named ``ALL`` in the current working
folder can disambiguate by passing ``./ALL``."""

_REVIVE_ABANDONED_ALL_SENTINEL = "ALL"
"""Argparse ``const=`` value for ``--revive-abandoned`` when invoked
without a specific URL. Chosen for the same readability rationale
as ``_FIND_MIRRORS_ALL_SENTINEL``. A URL beginning with ``ALL`` is
vanishingly unlikely, so the sentinel won't collide with a real
story identifier."""


def _handle_find_mirrors(args: argparse.Namespace) -> None:
    """Report suspected cross-site mirror pairs."""
    from .library import find_mirrors
    from .library.index import LibraryIndex
    from .library.mirrors import summarise

    idx = LibraryIndex.load()
    roots: list[Path] | None
    if args.find_mirrors and args.find_mirrors != _FIND_MIRRORS_ALL_SENTINEL:
        root = Path(args.find_mirrors)
        if not root.is_dir():
            print(f"Error: {root} is not a directory.", file=sys.stderr)
            sys.exit(1)
        roots = [root.resolve()]
    else:
        roots = None  # all indexed libraries

    candidates = find_mirrors(
        idx,
        roots=roots,
        use_first_chapter=not args.mirrors_metadata_only,
    )
    print(summarise(candidates))
    # Exit 2 when candidates were found so shell callers can branch
    # (mirrors the convention --scan-edits uses for drift detection).
    sys.exit(2 if candidates else 0)


_OLD_SEARCH_SYNTAX = re.compile(r'\*|"|\bNEAR\(|\s(?:OR|AND|NOT)\s')
"""What the old library search's own syntax looked like: dragon*, "a phrase", NEAR(a b), a OR b."""

_PROGRESS_EVERY = 50
"""Stories between the lines saying how far reading the library for its search has got."""


def _find_options(args: argparse.Namespace):
    """The Find options given on the command line."""
    from .text_find import FindOptions
    return FindOptions(match_case=args.match_case, whole_word=args.whole_word, regular_expression=args.regex)


def _say_old_search_index() -> None:
    """When the old library search index is still about: one line on stderr saying it is no longer used and can be deleted. The file is only looked at, never opened."""
    from .library.text_search import old_index_note
    note = old_index_note()
    if note:
        print(note, file=sys.stderr)


def _library_root_key(folder: str, library_index) -> str:
    """The library ``folder`` as library-index.json names it, or exit with why not."""
    root = Path(folder).expanduser()
    if not root.is_dir():
        print(f"Error: {root} is not a directory.", file=sys.stderr)
        sys.exit(1)
    key = str(root.resolve())
    if key not in library_index.library_roots():
        print(f"Error: no library is indexed at {key}. --scan-library {key} indexes it.", file=sys.stderr)
        sys.exit(1)
    return key


def _stories(count: int) -> str:
    return f"{count:,} stor{'y' if count == 1 else 'ies'}"


def _say_what_wasnt_found_or_read(report) -> None:
    """After bringing the search index up to date, on stderr: libraries whose folders aren't there, stories with no file where the library says, and stories that couldn't be read. Each line says what bringing the index up to date found, not what the search left out: the search reads the index after, and another copy of Ficary may change it in between (a story with no file where the library says is still searched where the index found its file before, when that file is there unchanged; a story another copy reads meanwhile is searched). Only libraries that aren't there are never searched: the search is given just the ones that are."""
    for root in report.missing_libraries:
        print(f"The library folder {root} isn't there, so its stories weren't searched.", file=sys.stderr)
    if report.missing:
        print(f"{_stories(report.missing)} had no file where the library says. --library-doctor DIR looks into that.", file=sys.stderr)
    if report.unreadable:
        print(f"{_stories(report.unreadable)} couldn't be read. --populate-search DIR tries them again and says why.", file=sys.stderr)


def _handle_populate_search(args: argparse.Namespace) -> None:
    """Read every story in a library into the library's search index again."""
    from .library.index import LibraryIndex
    from .library.text_search import SearchIndexError, using_index

    library_index = LibraryIndex.load()
    key = _library_root_key(args.populate_search, library_index)
    _say_old_search_index()
    print(f"Reading every story in {key} for the library's search...")

    def progress(done: int, total: int, read: int) -> None:
        if done and done % _PROGRESS_EVERY == 0 and done < total:
            print(f"  {done:,} of {total:,} stories read.", flush=True)

    try:
        report = using_index(lambda index: index.bring_up_to_date(library_index, [key], force=True, progress=progress))
    except SearchIndexError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    print(f"Read {_stories(report.read)} ({report.chapters_read:,} chapter{'s' if report.chapters_read != 1 else ''}).")
    if report.unreadable_now:
        print(f"{_stories(len(report.unreadable_now))} couldn't be read:")
        for relpath, why in report.unreadable_now:
            # A place the search can't store can have half a UTF-16 pair in it, which no console prints: written as \udcff instead.
            print(f"  {relpath}: {why}".encode("utf-8", "backslashreplace").decode("utf-8"))
    if report.missing:
        print(f"{_stories(report.missing)} had no file where the library says. --library-doctor {key} looks into that.")
    sys.exit(0)


def _handle_library_search(args: argparse.Namespace) -> None:
    """Find text in every story in the library, the way the reader's Find does."""
    from .library.index import LibraryIndex
    from .library.text_search import SearchIndexError, using_index
    from .text_find import FindError, Matcher, Search, is_empty_query

    query = args.library_search
    if is_empty_query(query):
        print("Error: --library-search needs something to search for.", file=sys.stderr)
        sys.exit(1)
    search = Search(query, _find_options(args))
    try:
        # A pattern that can't be used is said before anything is read.
        Matcher(search.query, search.options)
    except FindError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    library_index = LibraryIndex.load()
    roots = [_library_root_key(args.library_dir, library_index)] if args.library_dir else None
    _say_old_search_index()

    def progress(done: int, total: int, read: int) -> None:
        if read and done and done % _PROGRESS_EVERY == 0 and done < total:
            print(f"Reading stories for the search: {done:,} of {total:,} checked, {read:,} read.", file=sys.stderr, flush=True)

    def bring_up_to_date_and_search(index):
        report = index.bring_up_to_date(library_index, roots, progress=progress)
        return report, index.search(search, library_index, report.roots)

    try:
        report, found = using_index(bring_up_to_date_and_search)
    except FindError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    except SearchIndexError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    if report.read:
        print(f"Read {_stories(report.read)} into the search index.", file=sys.stderr)
    _say_what_wasnt_found_or_read(report)

    if not found:
        print(f"Nothing in the library matches {query!r}.")
        if not search.options.regular_expression and _OLD_SEARCH_SYNTAX.search(query):
            print(
                "Searches no longer use the old search syntax (OR, AND, NOT, NEAR, * and quotes): "
                "the text is found exactly as typed. --regex searches with a regular expression."
            )
        sys.exit(1)

    shown = found[:args.library_search_limit] if args.library_search_limit and args.library_search_limit > 0 else found
    # Most matches first, whichever library each story is in: the library is said wherever the next story is in another.
    last_root = None
    for story in shown:
        if story.root != last_root:
            if last_root is not None:
                print()
            print(f"Library: {story.root}")
            last_root = story.root
        name = f"{story.title} — {story.author}" if story.author else story.title
        print(f"  {name}: {story.count_in_words()}")
        print(f"    {story.relpath}")
        for row in story.rows:
            print(f"    {row.label}")
    print()
    if len(shown) < len(found):
        print(
            f"{_stories(len(found))} match; only the {_stories(len(shown))} with the most matches "
            f"{'is' if len(shown) == 1 else 'are'} shown (--library-search-limit)."
        )
    else:
        print(f"{_stories(len(found))} {'matches' if len(found) == 1 else 'match'}.")
    sys.exit(0)


def _handle_find_in(args: argparse.Namespace) -> None:
    """Find text in one story file, the way the reader's Find All does: every paragraph with a match."""
    from .library.text_search import chapter_text_for_find
    from .reader.find import Place, find_all_in_story, row_label
    from .reader.source import ReaderSourceError, StorySource
    from .text_find import FindError, Matcher, TimeBudget, is_empty_query

    file_name, query = args.find_in
    if is_empty_query(query):
        print("Error: --find-in needs something to search for.", file=sys.stderr)
        sys.exit(1)
    path = Path(file_name).expanduser()
    if not path.is_file():
        print(f"Error: {path} is not a file.", file=sys.stderr)
        sys.exit(1)
    try:
        matcher = Matcher(query, _find_options(args))
    except FindError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    try:
        # As the reader's Open reader reads a file it is given.
        source = StorySource.from_file(path)
    except (ReaderSourceError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    texts: dict[int, str] = {}

    def text_of(number: int) -> str:
        if number not in texts:
            texts[number] = chapter_text_for_find(source, number)
        return texts[number]

    try:
        all_found = find_all_in_story(matcher, TimeBudget(), chapter_count=source.chapter_count(), text_of=text_of, origin=Place(1, 0))
    except FindError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    if not all_found.lines:
        print("Not found.")
        sys.exit(1)
    for line in all_found.lines:
        print(row_label(source.chapter_heading(line.chapter), text_of(line.chapter), line))
    count = len(all_found.lines)
    print(f"{count:,} paragraph{'s' if count != 1 else ''}.")
    sys.exit(0)


def _handle_cache_doctor(args: argparse.Namespace) -> None:
    """Report (and optionally prune) scraper cache contents."""
    from .cache_doctor import check_cache, prune
    from .library.index import LibraryIndex

    idx = LibraryIndex.load()
    report = check_cache(index=idx)
    print(report.summary())
    if args.prune and report.orphan_entries:
        result = prune(report)
        print("\n" + result.summary())
        if result.quarantine_dir is not None:
            from .heal_manifest import HealManifest, write_manifest
            manifest_path = write_manifest(HealManifest(
                label="--cache-doctor --prune",
                cache_quarantine_dir=str(result.quarantine_dir),
                pruned_cache_entries=int(result.pruned or 0),
            ))
            print(f"(Manifest: {manifest_path}; undo with "
                  "--doctor-restore-last)")
    elif report.orphan_entries and not args.prune:
        print(
            "\nRun again with --prune to quarantine the orphan entries "
            "(recoverable for 14 days via --doctor-restore-last).",
        )
    sys.exit(0)


def _handle_revive_abandoned(args: argparse.Namespace) -> None:
    """Clear the abandoned flag on one or every marked story."""
    from .library import revive_abandoned
    from .library.index import LibraryIndex

    idx = LibraryIndex.load()
    roots: list[Path] | None
    if args.library_dir:
        r = Path(args.library_dir)
        if not r.is_dir():
            print(f"Error: {r} is not a directory.", file=sys.stderr)
            sys.exit(1)
        roots = [r.resolve()]
    else:
        roots = None

    value = args.revive_abandoned
    urls: list[str] | None
    revive_all = False
    if value == _REVIVE_ABANDONED_ALL_SENTINEL:
        urls = None
        # Explicit opt-in required by the library helper to bulk-clear
        # — the sentinel here IS that opt-in from the CLI's POV.
        revive_all = True
    else:
        urls = [value]

    report = revive_abandoned(idx, urls=urls, roots=roots, revive_all=revive_all)
    if report.revived:
        idx.save()
    print(report.summary())
    for url, rel in report.revived:
        print(f"  revived: {rel or '(no path)'}  {url}")
    for url in report.missing:
        print(f"  no abandoned entry for: {url}")
    sys.exit(0 if report.revived else 1)


def _handle_list_abandoned(args: argparse.Namespace) -> None:
    """Print every currently-abandoned story across the library."""
    from .library import list_abandoned
    from .library.index import LibraryIndex

    idx = LibraryIndex.load()
    roots: list[Path] | None
    if args.library_dir:
        r = Path(args.library_dir)
        if not r.is_dir():
            print(f"Error: {r} is not a directory.", file=sys.stderr)
            sys.exit(1)
        roots = [r.resolve()]
    else:
        roots = None

    rows = list_abandoned(idx, roots=roots)
    if not rows:
        print("No abandoned stories in the indexed libraries.")
        sys.exit(0)

    last_root: Path | None = None
    for row in rows:
        if row.root != last_root:
            if last_root is not None:
                print()
            print(f"Library: {row.root}")
            last_root = row.root
        marked = row.abandoned_at[:10] if row.abandoned_at else "?"
        title = row.title or "(no title)"
        author = row.author or "(no author)"
        print(f"  {title} — {author}  [marked {marked}]")
        print(f"    {row.relpath or '(unknown path)'}")
        print(f"    {row.url}")
    print(f"\n{len(rows)} abandoned stor{'y' if len(rows) == 1 else 'ies'}.")
    sys.exit(0)


def _handle_full_doctor(args: argparse.Namespace) -> None:
    """Run every health check in one pass: library / watchlist / cache."""
    from .doctor import check_all, heal_all

    report = check_all()
    print(report.summary())
    if report.is_clean():
        sys.exit(0)
    destructive = args.heal_all or (
        args.heal_drop_missing and args.heal_prune_stale
        and args.heal_drop_watches
    )
    if not (args.heal or destructive):
        print(
            "\nRun again with --heal for the safe fixes; --heal-all "
            "also drops missing/stale index entries, deletes "
            "unrepairable watches, and quarantines orphan caches "
            "(snapshotted; undo with --doctor-restore-last)."
        )
        sys.exit(2)

    if not destructive:
        # Safe heal: reversible fixes only (stat-cache refresh, orphan
        # indexing). Nothing is removed, so no snapshot/manifest needed.
        result = heal_all(report, destructive=False)
        print("\n" + result.summary())
        print(
            "\nSafe fixes applied. Data-removing fixes were NOT "
            "(--heal-all to opt in)."
        )
        sys.exit(0)

    # Destructive path. Capture manifest-owned snapshots and write the
    # recovery manifest BEFORE dropping anything: a crash mid-heal then
    # still leaves a working --doctor-restore-last, and the snapshots live
    # with the manifest instead of the rolling backup pool that could prune
    # them out from under it.
    from .heal_manifest import (
        HealManifest,
        capture_snapshot,
        update_manifest,
        write_manifest,
    )
    from .library.index import default_index_path
    from .watchlist import WatchlistStore

    index_snapshot = capture_snapshot(default_index_path(), "index")

    watchlist_snapshot = None
    do_watchlist = True
    try:
        store = WatchlistStore.load_default()
        watchlist_path = Path(store.path)
    except Exception:
        logger.debug("Watchlist load failed before heal", exc_info=True)
        watchlist_path = None
    if watchlist_path is not None and watchlist_path.exists():
        watchlist_snapshot = capture_snapshot(watchlist_path, "watchlist")
        if watchlist_snapshot is None:
            # Couldn't snapshot — don't drop watches with no way back.
            do_watchlist = False
            print(
                "  Warning: couldn't snapshot the watchlist; skipping the "
                "watchlist heal so no watches are dropped without a restore "
                "point.",
                file=sys.stderr,
            )

    manifest = HealManifest(
        label="--doctor --heal-all",
        index_snapshot=str(index_snapshot) if index_snapshot else None,
        watchlist_snapshot=str(watchlist_snapshot) if watchlist_snapshot else None,
    )
    write_manifest(manifest)

    result = heal_all(
        report, destructive=True, auto_backup=False, do_watchlist=do_watchlist,
    )
    print("\n" + result.summary())

    # Record what actually changed + where the cache went, now that the
    # heal has run.
    manifest.cache_quarantine_dir = (
        str(result.cache_quarantine_dir) if result.cache_quarantine_dir else None
    )
    manifest.dropped_index_entries = sum(
        (hr.removed_missing + hr.removed_stale_untrackable
         + hr.removed_stale_duplicates)
        for hr in result.library_heals.values()
    )
    manifest.dropped_watches = int(
        result.watchlist_heal.removed if result.watchlist_heal else 0
    )
    manifest.pruned_cache_entries = int(result.cache_pruned or 0)
    update_manifest(manifest)
    print(f"(Manifest: {manifest.path}; undo with --doctor-restore-last)")
    sys.exit(0)


def _handle_populate_hashes(args: argparse.Namespace) -> None:
    """Seed chapter-content hashes for every story in DIR by parsing
    local EPUB/HTML files. Read-only against the network."""
    from .library import bootstrap_hashes
    from .library.index import LibraryIndex

    root = Path(args.populate_hashes)
    if not root.is_dir():
        print(f"Error: {root} is not a directory.", file=sys.stderr)
        sys.exit(1)

    idx = LibraryIndex.load()
    report = bootstrap_hashes(
        root.resolve(), idx, force=args.force_rehash,
    )
    if report.populated:
        idx.save()
    print(report.summary())
    sys.exit(0)


def _handle_scan_edits(args: argparse.Namespace) -> None:
    """Probe every story in DIR and compare fresh hashes to stored."""
    from .library import scan_edits
    from .library.index import LibraryIndex

    root = Path(args.scan_edits)
    if not root.is_dir():
        print(f"Error: {root} is not a directory.", file=sys.stderr)
        sys.exit(1)

    idx = LibraryIndex.load()

    def progress(n, total, url):
        print(f"  [{n}/{total}] {url}", flush=True)

    report = scan_edits(root.resolve(), idx, progress=progress)
    print()
    print(report.summary())
    # Exit non-zero when drift was found so shell callers can branch.
    sys.exit(0 if report.is_clean() else 2)


def _handle_watchlist_doctor(args: argparse.Namespace) -> None:
    """Diagnose (and optionally heal) the watchlist file."""
    from .watchlist import WatchlistStore
    from .watchlist_doctor import check_watchlist, heal_watchlist

    store = WatchlistStore.load_default()
    report = check_watchlist(store)
    print(report.summary())
    if report.is_clean():
        sys.exit(0)
    if not (args.heal_drop_watches or args.heal_all):
        print(
            "\nDropping unrepairable entries (invalid type, empty "
            "target, unsupported site, unresolvable URL, duplicates) "
            "DELETES watches — opt in with --heal-drop-watches (or "
            "--heal-all). The watchlist is snapshotted first and "
            "--doctor-restore-last undoes it.",
        )
        sys.exit(2)
    from .heal_manifest import (
        HealManifest,
        capture_snapshot,
        update_manifest,
        write_manifest,
    )
    # Snapshot into manifest-owned storage and write the manifest BEFORE
    # dropping watches (mirrors --doctor --heal-all). We're only here
    # because the report wasn't clean, so the file exists; a None snapshot
    # means the copy failed — refuse rather than drop with no way back.
    snapshot = capture_snapshot(store.path, "watchlist")
    if snapshot is None:
        print(
            "Error: couldn't snapshot the watchlist before healing; "
            "aborting so no watches are dropped without a restore point.",
            file=sys.stderr,
        )
        sys.exit(1)
    manifest = HealManifest(
        label="--watchlist-doctor heal",
        watchlist_snapshot=str(snapshot),
    )
    write_manifest(manifest)
    result = heal_watchlist(
        store,
        report,
        drop_invalid_type=True,
        drop_empty_target=True,
        drop_unsupported_site=True,
        drop_unresolvable_url=True,
        drop_duplicates=True,
    )
    print("\n" + result.summary())
    manifest.dropped_watches = int(result.removed or 0)
    update_manifest(manifest)
    print(f"(Watchlist snapshot: {snapshot}; manifest: {manifest.path}; "
          "undo with --doctor-restore-last)")
    sys.exit(0)


def _handle_backup_index() -> None:
    """Write a timestamped copy of the current library index."""
    from .library.backup import backup
    from .library.index import default_index_path

    idx_path = default_index_path()
    if not idx_path.exists():
        print(
            f"No library index at {idx_path} — nothing to back up.",
            file=sys.stderr,
        )
        sys.exit(1)
    backup_path = backup(idx_path)
    print(f"Backup created: {backup_path}")
    sys.exit(0)


def _handle_list_backups() -> None:
    """Print every existing library-index backup, newest first."""
    from .library.backup import list_backups
    from .library.index import default_index_path

    idx_path = default_index_path()
    backups = list_backups(idx_path)
    if not backups:
        print(f"No backups for {idx_path}.")
        sys.exit(0)
    print("Library-index backups (newest first):")
    for p in backups:
        size = p.stat().st_size
        print(f"  {p.name}  ({size} bytes)")
    sys.exit(0)


def _handle_discard_bad_index() -> None:
    """Clear the save-blocker flag set by load() when the original
    library index was unreadable and couldn't be snapshotted.

    The blocker is a safety gate — it stops the next save() from
    atomically overwriting a corrupt-but-recoverable original. Once
    the user has either manually rescued the original (by hand-editing
    or restoring from filesystem backup) or accepted that it's
    unrecoverable, this flag clears the gate so subsequent saves
    proceed normally.
    """
    from .library.index import LibraryIndex, default_index_path

    idx = LibraryIndex.load()
    if idx.save_blocker is None:
        print(
            f"No save blocker on {default_index_path()}; nothing to discard."
        )
        sys.exit(0)
    print(f"Discarding save-blocker: {idx.save_blocker}")
    idx.discard_save_blocker()
    # Write the empty index now. Clearing the flag alone used to last
    # only until this process exited: the next run loaded the same
    # unreadable file and was blocked again, so the option never
    # unblocked anything.
    try:
        idx.save()
    except Exception as exc:  # noqa: BLE001 - reported, not raised
        print(f"Could not write a new library index at {default_index_path()}: {exc}")
        sys.exit(1)
    print(
        f"Started a new, empty library index at {default_index_path()}. "
        "Run --scan-library to add the stories in your library folder "
        "back, or --list-backups and --restore-index <BACKUP> to go "
        "back to an earlier copy."
    )
    sys.exit(0)


def _handle_restore_index(args: argparse.Namespace) -> None:
    """Overwrite the current library index with a previously-taken
    backup file's contents. Atomic: succeeds fully or not at all."""
    from .library.backup import restore
    from .library.index import default_index_path

    backup_path = Path(args.restore_index)
    if not backup_path.exists():
        print(f"Error: {backup_path} does not exist.", file=sys.stderr)
        sys.exit(1)
    idx_path = default_index_path()
    restore(backup_path, idx_path)
    print(f"Restored {idx_path} from {backup_path}.")
    sys.exit(0)


def _handle_doctor_restore_last() -> None:
    """Roll back the most recent destructive doctor heal: restore the
    snapshots named in the newest heal manifest and move quarantined
    cache entries back into place."""
    from .heal_manifest import latest_manifest, mark_restored
    from .library.backup import restore
    from .library.index import default_index_path

    manifest = latest_manifest()
    if manifest is None or not manifest.has_anything_to_restore():
        print(
            "No heal manifest with anything to restore. Destructive "
            "heals (--heal-drop-missing/--heal-prune-stale/"
            "--heal-drop-watches/--heal-all, --cache-doctor --prune) "
            "write one automatically.",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"Restoring heal from {manifest.created_at} ({manifest.label})")
    if manifest.restored_at:
        print(f"  Note: already restored once at {manifest.restored_at}.")

    restored_any = False

    if manifest.index_snapshot:
        snap = Path(manifest.index_snapshot)
        if snap.exists():
            restore(snap, default_index_path())
            print(f"  Library index restored from {snap.name}.")
            restored_any = True
        else:
            print(f"  Index snapshot missing: {snap}", file=sys.stderr)

    if manifest.watchlist_snapshot:
        from .watchlist import WatchlistStore
        snap = Path(manifest.watchlist_snapshot)
        if snap.exists():
            store = WatchlistStore.load_default()
            restore(snap, store.path)
            print(f"  Watchlist restored from {snap.name}.")
            restored_any = True
        else:
            print(f"  Watchlist snapshot missing: {snap}", file=sys.stderr)

    if manifest.cache_quarantine_dir:
        quarantine = Path(manifest.cache_quarantine_dir)
        if quarantine.is_dir():
            cache_root = quarantine.parent.parent  # <root>/.trash/<stamp>
            moved = skipped = 0
            for entry in quarantine.iterdir():
                target = cache_root / entry.name
                if target.exists():
                    skipped += 1
                    continue
                try:
                    os.replace(entry, target)
                    moved += 1
                except OSError:
                    skipped += 1
            print(
                f"  Cache: {moved} quarantined entr"
                f"{'y' if moved == 1 else 'ies'} moved back"
                + (f", {skipped} skipped (already present/locked)"
                   if skipped else "") + "."
            )
            if moved:
                restored_any = True
            try:
                quarantine.rmdir()
            except OSError:
                pass
        else:
            print(f"  Quarantine dir missing: {quarantine}", file=sys.stderr)

    mark_restored(manifest)
    if not restored_any:
        # Every referenced artifact was missing/empty — the undo was a
        # no-op. Exit non-zero so a script gating on the exit code doesn't
        # read a failed restore as success.
        print(
            "Nothing was restored — the snapshots this manifest references "
            "are missing.",
            file=sys.stderr,
        )
        sys.exit(1)
    sys.exit(0)


def _refresh_library_search_for(
    index: "LibraryIndex",
    root: Path,
    url: str,
) -> None:
    """Read one just-updated story into the library's search index, if there is one yet.

    Best effort, and only a head start: the next search finds every new or changed file before it searches anyway. Without an index yet (nobody has searched the library) nothing is made here: the first search builds it.
    """
    try:
        from .library.text_search import LibraryStory, StoryTextIndex, default_db_path
        from .sites import canonical_url
    except ImportError:
        return
    if not default_db_path().exists():
        return
    entry = index.lookup_by_url(root, url) if hasattr(index, "lookup_by_url") else None
    if entry is None:
        return
    try:
        # create=False: an index deleted since the look above isn't made again here, holding one story.
        with StoryTextIndex(default_db_path(), create=False) as search_index:
            search_index.refresh_story(LibraryStory(str(root), canonical_url(url) or url, entry))
    except Exception:
        logger.debug("library search refresh failed for %s", url, exc_info=True)


def _handle_update_library(args: argparse.Namespace) -> None:
    """Check every indexed story in a library for new chapters upstream."""
    from .library.refresh import build_refresh_queue
    from .library.scanner import record_downloaded_file

    root = Path(args.update_library)
    if not root.is_dir():
        print(f"Error: {root} is not a directory.", file=sys.stderr)
        sys.exit(1)
    root_resolved = root.resolve()

    try:
        check_format_deps(args.format)
    except ImportError as exc:
        print(f"Missing dependency: {exc}", file=sys.stderr)
        sys.exit(1)

    workers = max(1, int(args.probe_workers))
    recheck_interval = 0 if args.force_recheck else int(
        args.recheck_interval or 0
    )
    stale_complete_days = 0 if args.force_recheck else int(
        getattr(args, "skip_stale_complete", 0) or 0
    )
    # --force-recheck is the global "probe everything" escape hatch:
    # it bypasses the TTL, the stale-complete gate, AND the default
    # Complete/Abandoned skip. A user who wants to specifically
    # include completed fics for one run can also pass
    # --no-skip-complete on its own.
    skip_complete_eff = (
        False if args.force_recheck else bool(args.skip_complete)
    )
    mode_bits = []
    if args.dry_run:
        mode_bits.append("dry-run")
    if skip_complete_eff:
        mode_bits.append("skipping Complete/Abandoned")
    else:
        mode_bits.append("probing every status")
    if stale_complete_days > 0:
        mode_bits.append(f"skip stale-complete >{stale_complete_days}d")
    mode_bits.append(f"{workers} probe worker{'s' if workers != 1 else ''}")
    mode = f" ({', '.join(mode_bits)})"

    probe_queue, skipped = build_refresh_queue(
        root_resolved,
        skip_complete=skip_complete_eff,
        recheck_interval_s=recheck_interval,
        skip_stale_complete_days=stale_complete_days,
        retry_cannot_update=bool(args.force_recheck),
    )
    if not probe_queue and not skipped:
        print(
            f"No indexed stories for {root}. "
            "Run --scan-library first."
        )
        sys.exit(0)

    total_indexed = len(probe_queue) + len(skipped)
    print(
        f"Checking {total_indexed} indexed "
        f"stor{'y' if total_indexed == 1 else 'ies'} "
        f"in {root_resolved}{mode}...\n"
    )

    # Incremental stamping: same pattern as the GUI's Check for
    # Updates. Flushes every N probes so a Ctrl+C mid-run keeps the
    # work done so far — previously an interrupted 800-story probe
    # left no trace of the completed entries and the next run
    # re-checked every one of them. As of the resume-aware refactor
    # we also carry the per-URL remote chapter count so build_refresh_queue
    # on the next run can spot pending downloads without re-probing.
    _STAMP_FLUSH_EVERY = 25
    # Single lock guards every read-modify-write of the LibraryIndex on
    # disk. Previously a separate ``_stamp_lock`` (probe completions) and
    # ``_hash_lock`` (download completions) each serialised their own RMW
    # cycle, but neither blocked the other — so a probe-flush and a
    # hash-write running concurrently both ``LibraryIndex.load()``'d the
    # same on-disk state, applied disjoint mutations, and saved. The
    # second save overwrote the first's mutation. Unifying the locks
    # makes the index update strictly serial.
    _index_lock = threading.Lock()
    _pending_stamps: dict[str, int | None] = {}

    def _flush_stamps_locked() -> None:
        if not _pending_stamps or args.dry_run:
            return
        try:
            from .library.index import LibraryIndex
            idx = LibraryIndex.load()
            idx.mark_probed(root_resolved, dict(_pending_stamps))
        except (OSError, ValueError) as exc:
            logger.exception(
                "probe-stamp flush failed (pending=%d)",
                len(_pending_stamps),
            )
            print(f"Warning: probe-stamp flush failed: {exc}")
        _pending_stamps.clear()

    def _on_probe_complete(url: str, remote_count: int | None = None) -> None:
        with _index_lock:
            _pending_stamps[url] = remote_count
            if len(_pending_stamps) >= _STAMP_FLUSH_EVERY:
                _flush_stamps_locked()

    # Per-download hash refresh. After every story is successfully
    # written to disk, re-hash its chapters and persist the list to
    # the library index so the next ``--scan-edits`` run has a
    # current baseline. The hashing is cheap (microseconds per
    # chapter); the index save is batched inside the helper by only
    # saving when something actually changed.

    # The books this run rewrote, to refresh in the index at the end.
    updated_files: list[Path] = []

    def _on_download_complete(url: str, path: "Path") -> None:
        if args.dry_run:
            return
        updated_files.append(path)
        try:
            from .library import compute_local_hashes, store_hashes
            from .library.index import LibraryIndex
        except ImportError:
            return
        try:
            hashes = compute_local_hashes(path)
        except Exception:
            logger.debug(
                "chapter-hash refresh skipped for %s", url,
                exc_info=True,
            )
            return
        with _index_lock:
            try:
                idx_local = LibraryIndex.load()
                if store_hashes(idx_local, root_resolved, url, hashes):
                    idx_local.save()
                _refresh_library_search_for(idx_local, root_resolved, url)
            except (OSError, ValueError):
                logger.debug(
                    "chapter-hash write skipped for %s", url,
                    exc_info=True,
                )

    def _on_cannot_update(url: str, path: "Path", why: str) -> None:
        # Leaves the story out of later updates while its book is unchanged.
        if args.dry_run:
            return
        with _index_lock:
            try:
                from .library.index import LibraryIndex
                LibraryIndex.load().mark_cannot_update(root_resolved, url, why, path)
            except (OSError, ValueError):
                logger.debug("Could not note that %s can't be updated", url, exc_info=True)

    exit_code = _run_update_queue(
        probe_queue, args, workers,
        skipped_count=len(skipped),
        label="Library update",
        on_probe_complete=_on_probe_complete,
        on_download_complete=_on_download_complete,
        on_cannot_update=_on_cannot_update,
    )

    # Final flush of any stamps under the batch threshold, plus a
    # belt-and-braces pass over the entire probe_queue so any entry
    # whose probe raised something unexpected (and so never hit
    # on_probe_complete) still gets its timestamp. The double-stamp
    # is cheap — a touched URL is skipped on the second pass.
    if probe_queue and not args.dry_run:
        # Hold _index_lock around BOTH the flush and the belt-and-braces
        # mark_probed. Without this, a download-complete callback firing
        # from another worker between the two could load + save the index
        # in the middle of our flush+mark sequence and lose stamps.
        with _index_lock:
            _flush_stamps_locked()
            try:
                from .library.index import LibraryIndex
                idx = LibraryIndex.load()
                idx.mark_probed(
                    root_resolved, [item["url"] for item in probe_queue],
                )
            except (OSError, ValueError) as exc:
                logger.debug("Failed to stamp last_probed", exc_info=True)
                print(f"\nWarning: could not record probe timestamps: {exc}")

    # Refresh the index entries of the books this run rewrote, so their
    # chapter counts are current and the next run doesn't fetch them
    # again. Only those: this used to rescan the whole library, which
    # reads every book, and on a big library (or one in Dropbox, where
    # opening a book can mean downloading it first) that took minutes
    # after the summary had said the update was complete.
    for path in updated_files:
        record_downloaded_file(path, library_root=root_resolved)

    sys.exit(exit_code)


def _handle_reorganize(args: argparse.Namespace) -> None:
    """Plan (and optionally apply) file moves to match the library template."""
    from .library.backup import snapshot_before
    from .library.index import default_index_path
    from .library.reorganizer import apply as apply_moves
    from .library.reorganizer import plan_with_conflicts
    from .library.template import DEFAULT_MISC_FOLDER, DEFAULT_TEMPLATE
    from .prefs import (
        KEY_LIBRARY_MISC_FOLDER,
        KEY_LIBRARY_PATH_TEMPLATE,
        Prefs,
    )

    root = Path(args.reorganize)
    if not root.is_dir():
        print(f"Error: {root} is not a directory.", file=sys.stderr)
        sys.exit(1)

    prefs = Prefs()
    template = prefs.get(KEY_LIBRARY_PATH_TEMPLATE) or DEFAULT_TEMPLATE
    misc_folder = prefs.get(KEY_LIBRARY_MISC_FOLDER) or DEFAULT_MISC_FOLDER

    plan_result = plan_with_conflicts(
        root, template=template, misc_folder=misc_folder,
    )
    moves = plan_result.moves
    conflicts = plan_result.conflicts

    if not moves and not conflicts:
        print(f"Library at {root} is already organized — no moves needed.")
        sys.exit(0)

    root_resolved = root.resolve()
    print(f"{len(moves)} move(s) planned for {root_resolved}:\n")
    for op in moves:
        src_rel = op.source.relative_to(root_resolved) if op.source.is_relative_to(
            root_resolved
        ) else op.source
        tgt_rel = op.target.relative_to(root_resolved)
        arrow = "renamed to" if op.is_rename else "->"
        print(f"  {src_rel}  {arrow}  {tgt_rel}")

    if conflicts:
        # Surface collisions at plan time so the user knows why N moves
        # were planned but only K will land. Each cluster is two or more
        # distinct stories rendering to the same target path; the user
        # has to decide which one wins (rename a fandom, edit metadata,
        # ...) before --apply will move both.
        print(
            f"\n{len(conflicts)} planned move(s) collide on the same "
            "target path and were not queued for apply. Resolve before "
            "re-running --apply:\n"
        )
        for target, ops in conflicts:
            tgt_rel = (
                target.relative_to(root_resolved)
                if target.is_relative_to(root_resolved) else target
            )
            print(f"  conflict at {tgt_rel}:")
            for op in ops:
                src_rel = (
                    op.source.relative_to(root_resolved)
                    if op.source.is_relative_to(root_resolved) else op.source
                )
                print(f"    {src_rel}  ({op.source_url})")

    if not args.apply:
        print(
            "\nDry run. Re-run with --apply to execute these moves."
        )
        sys.exit(0)

    if not moves:
        print(
            "\nNothing to apply — every planned move collided with another."
        )
        sys.exit(1)

    # V2 — snapshot before the destructive op so a misdiagnosed
    # reorganize can be rolled back with ``--restore-index``. Closes
    # the documentation-claim/code-reality gap where the help text
    # promised an auto-backup that never actually happened.
    snapshot_before(f"--reorganize --apply on {root_resolved}", default_index_path())

    print("\nApplying...")
    result = apply_moves(root, moves)
    print(
        f"Applied {result.applied}, skipped {result.skipped}, "
        f"errors {result.errors}."
    )
    if result.messages:
        for msg in result.messages[:20]:
            print(f"  {msg}")
        if len(result.messages) > 20:
            print(f"  ... and {len(result.messages) - 20} more")
    sys.exit(0 if result.errors == 0 else 1)


def _handle_watch(args: argparse.Namespace) -> None:
    """Clipboard watch mode: poll clipboard for FFN/FicWad URLs."""
    try:
        import pyperclip
    except ImportError:
        print(
            "Error: pyperclip is required for --watch mode.\n"
            "Install it with:  pip install ficary[clipboard]",
            file=sys.stderr,
        )
        sys.exit(1)

    import time

    if args.format is None:
        args.format = "epub"

    # Library auto-sort: if --output wasn't given and a library path
    # is configured in prefs, route fresh downloads into the library
    # and let _download_one derive the per-story subdir from metadata.
    # An explicit --output always wins so power users keep their
    # one-off overrides.
    _apply_library_autosort(args)

    if args.output is None:
        args.output = "."

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    downloaded = set()
    last_clip = ""

    print(
        "Watching clipboard... paste any fanfiction URL "
        "(FFN, AO3, Royal Road, Wattpad, FicWad, MediaMiner, Literotica, "
        "AFF, StoriesOnline, Nifty, SexStories, MCStories, Lushstories, "
        "Fictionmania, TGStorytime, Chyoa, Dark Wanderer, GreatFeet) "
        "to download."
    )
    print("Press Ctrl+C to stop.\n")

    try:
        # Grab current clipboard so we don't immediately trigger on old content
        try:
            last_clip = pyperclip.paste() or ""
        except Exception:
            last_clip = ""

        while True:
            time.sleep(2)
            try:
                clip = pyperclip.paste() or ""
            except Exception:
                continue

            if clip == last_clip:
                continue
            last_clip = clip

            url = extract_story_url(clip)
            if not url:
                continue

            if url in downloaded:
                continue

            downloaded.add(url)
            print(f"Detected URL: {url}")
            ok = _download_one(url, args, output_dir)
            if ok:
                print(f"\nDone. Still watching... ({len(downloaded)} downloaded so far)\n")
            else:
                print("\nFailed. Still watching...\n")

    except KeyboardInterrupt:
        print(f"\nStopped. Downloaded {len(downloaded)} stories this session.")
        sys.exit(0)


def _package_version() -> str:
    """The shipped version string, without importing it at module load."""
    from . import __version__

    return __version__


def _build_parser() -> argparse.ArgumentParser:
    """Build the argparse parser for the CLI.

    All command-line flags are defined here. Kept separate from
    ``main`` so the dispatch logic stays readable and the parser can
    be tested / introspected (e.g. for shell completion) without
    running the full program.
    """
    parser = argparse.ArgumentParser(
        prog="ficary",
        description="Cross-platform fanfiction + erotica downloader",
        epilog=(
            # Made from the adapter table: the list written out here by
            # hand had fallen nine sites behind.
            "Supported sites: " + ", ".join(_supported_sites()) + "\n"
            "Name template placeholders: "
            "{title} {author} {id} {words} {status} {rating} {language} {chapters}"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    # Every command-line tool is expected to answer this, and it gives
    # a packaged build a meaningful smoke test: printing the version
    # proves the frozen bundle imported the package, where ``--help``
    # only proves argparse is present.
    parser.add_argument(
        "--version",
        action="version",
        version=f"ficary {_package_version()}",
        help="Print the version and exit",
    )
    parser.add_argument(
        "--make-translation",
        metavar="CODE",
        help=(
            "Make a language file for translating Ficary (CODE is a language "
            "code: fr, de, pt_BR), in the languages folder of Ficary's "
            "settings folder, or bring an existing one up to date with this "
            "version's strings, keeping every translation. Then check it. "
            "TRANSLATING.md says more."
        ),
    )
    parser.add_argument(
        "--check-translation",
        metavar="CODE_OR_FILE",
        help=(
            "Check a language file (a language code, or the path of a .po "
            "file): what is left in English and why, Alt letters lost or "
            "doubled, and two labels on one screen with the same Alt letter"
        ),
    )
    parser.add_argument(
        "--check-reader-audio",
        action="store_true",
        help=(
            "Check whether the in-app reader's app voice and soundscapes "
            "can play on this computer, say what is missing if they "
            "cannot, and exit"
        ),
    )
    parser.add_argument(
        "--check-announcements",
        action="store_true",
        help=(
            "Check whether the app can tell your screen reader when a "
            "download or update finishes: says a test sentence through "
            "it if one is running, reports what is missing if not, and "
            "exits"
        ),
    )
    parser.add_argument(
        "url",
        nargs="*",
        help=(
            "One or more story URLs or numeric IDs "
            "(e.g. https://www.fanfiction.net/s/12345, "
            "https://ficwad.com/story/76962, or just 12345)"
        ),
    )
    parser.add_argument(
        "-b",
        "--batch",
        metavar="FILE",
        help=(
            "Read URLs from a file (one per line; blank lines and "
            "lines starting with # are skipped)"
        ),
    )
    parser.add_argument(
        "-u",
        "--update",
        metavar="FILE",
        help="Update an existing file — reads source URL, downloads new chapters",
    )
    parser.add_argument(
        "-U",
        "--update-all",
        metavar="DIR",
        help=(
            "Update every .epub/.html/.txt in DIR. Uses a cheap chapter-count "
            "probe per story so unchanged fics cost one HTTP request."
        ),
    )
    parser.add_argument(
        "--scan-library",
        metavar="DIR",
        help=(
            "Scan DIR for story files (.epub/.html/.txt) from any source — "
            "ficary, FanFicFare, FicHub, or bare scrapes — and record what "
            "was found in the library index. No moves, no downloads."
        ),
    )
    parser.add_argument(
        "--clear-library",
        action="store_true",
        help=(
            "With --scan-library: drop this library's existing index entries "
            "before scanning, so orphan files (deleted off disk) are removed."
        ),
    )
    parser.add_argument(
        "--abandoned-after-days",
        type=int,
        default=None,
        metavar="DAYS",
        help=(
            "With --scan-library: mark WIPs (status != Complete) "
            "that last updated on their site more than DAYS days ago "
            "as abandoned, so later update checks skip them; a story "
            "whose file gives no such date is left alone. "
            "Overrides the Library setting (730 days unless changed) "
            "for this run; 0 marks nothing."
        ),
    )
    parser.add_argument(
        "--revive-abandoned",
        nargs="?",
        const=_REVIVE_ABANDONED_ALL_SENTINEL,
        default=None,
        metavar="URL",
        help=(
            "Clear the abandoned flag on one URL, or every abandoned "
            "story across the library when invoked with no argument. "
            "Use --library-dir to scope to a single library root. "
            "Revived stories re-enter the --update-library probe "
            "queue on the next run."
        ),
    )
    parser.add_argument(
        "--list-abandoned",
        action="store_true",
        help=(
            "Print every story currently marked abandoned, newest "
            "mark first. Use --library-dir to scope to a single "
            "library root; otherwise every indexed library is listed."
        ),
    )
    parser.add_argument(
        "--reorganize",
        metavar="DIR",
        help=(
            "Plan the moves that would bring DIR into alignment with the "
            "library path template (default: <fandom>/<title> - "
            "<author>.<ext>). Reads from the library index; run "
            "--scan-library first. Dry-run by default — use --apply to "
            "actually move files."
        ),
    )
    parser.add_argument(
        "--update-library",
        metavar="DIR",
        help=(
            "Check every indexed story in DIR for new chapters upstream "
            "and download any updates in place. Uses the library index, "
            "so --scan-library must have run first. Works across all "
            "supported sources (ficary's own exports, FanFicFare, FicHub)."
        ),
    )
    parser.add_argument(
        "--review-library",
        metavar="DIR",
        help=(
            "Walk the untrackable list for DIR's library and prompt for "
            "a source URL per file. Confirmed entries are promoted into "
            "the stories list with MEDIUM confidence so subsequent "
            "--update-library runs pick them up."
        ),
    )
    parser.add_argument(
        "--library-doctor",
        metavar="DIR",
        help=(
            "Report index/disk drift for DIR's library: missing files, "
            "orphan files on disk not in the index, mtime/size cache "
            "drift, and stale untrackable records. Read-only by default "
            "— add --heal to apply fixes."
        ),
    )
    parser.add_argument(
        "--library-stats",
        metavar="DIR",
        help=(
            "Print a summary of DIR's library: total stories, counts "
            "by site/status/format, top fandoms, and freshness "
            "(never-probed, stale, pending updates). Read-only."
        ),
    )
    parser.add_argument(
        "--library-find",
        metavar="QUERY",
        help=(
            "Search the library index for stories whose title, "
            "author, fandom, or URL contains QUERY (case-insensitive). "
            "Use --library-dir to limit the search to one library "
            "root; otherwise all indexed libraries are searched."
        ),
    )
    parser.add_argument(
        "--library-dir",
        metavar="DIR",
        help=(
            "With --library-find / --library-search: limit the "
            "search to this library root instead of searching every "
            "indexed library."
        ),
    )
    parser.add_argument(
        "--library-search",
        metavar="QUERY",
        help=(
            "Find QUERY in the text of every story in the library, the "
            "way the reader's Find does: the text exactly as typed, in "
            "any case (see --match-case, --whole-word and --regex). "
            "Lists each story with a match, most matches first, with "
            "its first few paragraphs with a match. The first search "
            "reads every story, which takes a while on a big library; "
            "after that only new and changed stories are read. The old "
            "search syntax (OR, AND, NOT, NEAR, dragon*, quotes) no "
            "longer applies. --library-dir searches one library."
        ),
    )
    parser.add_argument(
        "--library-search-limit",
        type=int,
        default=50,
        metavar="N",
        help=(
            "With --library-search: show at most the N stories with "
            "the most matches (default: 50)."
        ),
    )
    parser.add_argument(
        "--populate-search",
        metavar="DIR",
        help=(
            "Read every story in DIR's library into the library's "
            "search index again, and list the ones that can't be read. "
            "Searches keep the index up to date on their own; this is "
            "for when something about it seems wrong."
        ),
    )
    parser.add_argument(
        "--find-in",
        nargs=2,
        metavar=("FILE", "QUERY"),
        help=(
            "Find QUERY in one story file, as the reader's Find All "
            "does: prints every paragraph with a match, after its "
            "chapter's heading, then how many."
        ),
    )
    parser.add_argument(
        "--match-case",
        action="store_true",
        help="With --library-search or --find-in: find only text in the same case.",
    )
    parser.add_argument(
        "--whole-word",
        action="store_true",
        help=(
            "With --library-search or --find-in: find only whole "
            "words, with no letter, digit or underscore just before "
            "or after."
        ),
    )
    parser.add_argument(
        "--regex",
        action="store_true",
        help=(
            "With --library-search or --find-in: QUERY is a regular "
            "expression. ^ and $ match at the start and end of each "
            "paragraph."
        ),
    )
    parser.add_argument(
        "--find-mirrors",
        nargs="?",
        const=_FIND_MIRRORS_ALL_SENTINEL,
        default=None,
        metavar="DIR",
        help=(
            "Scan every indexed story for possible cross-site "
            "mirrors (same work posted to FFN and AO3, Literotica "
            "and StoriesOnline, etc.). Requires at least two of "
            "three signals to flag a pair — normalised title match, "
            "normalised author match, and first-chapter word "
            "overlap — so common titles alone don't cause false "
            "positives. Pass DIR to scope to one library root; "
            "omit it to sweep every indexed library. Read-only — "
            "never deletes; the caller decides what to act on. "
            "Exits 2 when candidates are found so shell callers "
            "can branch."
        ),
    )
    parser.add_argument(
        "--mirrors-metadata-only",
        action="store_true",
        help=(
            "With --find-mirrors: skip the first-chapter overlap "
            "signal so the scan runs without touching story files. "
            "Faster on huge libraries, at the cost of missing pairs "
            "whose titles/authors drifted between mirrors."
        ),
    )
    parser.add_argument(
        "--populate-hashes",
        metavar="DIR",
        help=(
            "Seed chapter-content hashes for every story in DIR's "
            "library by re-parsing the local EPUB/HTML files. One-off "
            "bootstrap before the first --scan-edits run; subsequent "
            "downloads populate hashes automatically. Read-only "
            "against the network."
        ),
    )
    parser.add_argument(
        "--force-rehash",
        action="store_true",
        help=(
            "With --populate-hashes: re-compute hashes even for "
            "entries that already have a stored list. Default is to "
            "skip them so repeated bootstrap runs are cheap."
        ),
    )
    parser.add_argument(
        "--scan-edits",
        metavar="DIR",
        help=(
            "Probe every story in DIR's library and compare its "
            "upstream chapters to the stored hashes from "
            "--populate-hashes. Flags silent edits (content changed "
            "under an unchanged chapter count) and count changes. "
            "Expensive: fetches every story from upstream. Read-only "
            "— re-download flagged stories with --update-library or "
            "single-file --refetch-all."
        ),
    )
    parser.add_argument(
        "--watchlist-doctor",
        action="store_true",
        help=(
            "Check the watchlist file for malformed entries: invalid "
            "type, empty target URL, unsupported site, URL that no "
            "scraper recognises, and duplicates. Read-only by default "
            "— add --heal to drop unrepairable entries."
        ),
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help=(
            "Run every health check in one pass: library (all indexed "
            "roots), watchlist, and scraper cache. Read-only by "
            "default; add --heal to apply all safe fixes."
        ),
    )
    parser.add_argument(
        "--cache-doctor",
        action="store_true",
        help=(
            "Report on the scraper cache (~/.cache/ficary): size, "
            "per-site distribution, largest entries, and — when a "
            "library index exists — orphan cache directories for "
            "stories no longer tracked. Add --prune to remove the "
            "orphans."
        ),
    )
    parser.add_argument(
        "--prune",
        action="store_true",
        help=(
            "With --cache-doctor: delete orphan cache directories "
            "(stories no longer in any known library)."
        ),
    )
    parser.add_argument(
        "--backup-index",
        action="store_true",
        help=(
            "Copy the current library index to a timestamped sibling "
            "file for safe-keeping before risky operations. The "
            "destructive flows (--heal, --reorganize --apply) also "
            "auto-snapshot before mutating; this flag is for manual "
            "checkpoints outside those flows."
        ),
    )
    parser.add_argument(
        "--discard-bad-index",
        action="store_true",
        help=(
            "Clear the save-blocker flag set when ficary loaded an "
            "unreadable library index it couldn't snapshot. Use only "
            "after manually rescuing the original index, or when you "
            "accept that the original is unrecoverable and the empty "
            "in-memory copy may be saved over it."
        ),
    )
    parser.add_argument(
        "--list-backups",
        action="store_true",
        help=(
            "List every library-index backup on disk, newest first."
        ),
    )
    parser.add_argument(
        "--restore-index",
        metavar="BACKUP_FILE",
        help=(
            "Replace the current library index with BACKUP_FILE's "
            "contents. Atomic: the swap either completes fully or "
            "leaves the current index untouched."
        ),
    )
    parser.add_argument(
        "--heal",
        action="store_true",
        help=(
            "With the doctor flags: apply the SAFE fixes only (refresh "
            "stat cache, index orphan files). Data-removing fixes need "
            "their own opt-in: --heal-drop-missing, --heal-prune-stale, "
            "--heal-drop-watches, or --heal-all for everything."
        ),
    )
    parser.add_argument(
        "--heal-drop-missing",
        action="store_true",
        help=(
            "With --library-doctor/--doctor: also DROP index entries "
            "whose files are missing on disk. Snapshots the index and "
            "writes a heal manifest first (--doctor-restore-last "
            "rolls it back)."
        ),
    )
    parser.add_argument(
        "--heal-prune-stale",
        action="store_true",
        help=(
            "With --library-doctor/--doctor: also PRUNE stale "
            "untrackable and duplicate records from the index. "
            "Snapshot + manifest as with --heal-drop-missing."
        ),
    )
    parser.add_argument(
        "--heal-drop-watches",
        action="store_true",
        help=(
            "With --watchlist-doctor/--doctor: also DELETE unrepairable "
            "watches (invalid type, empty target, unsupported site, "
            "unresolvable URL, duplicates). Snapshots the watchlist "
            "and writes a heal manifest first."
        ),
    )
    parser.add_argument(
        "--heal-all",
        action="store_true",
        help=(
            "Shorthand for --heal plus every destructive heal category "
            "(drop-missing, prune-stale, drop-watches, cache prune "
            "with --doctor). Everything is snapshotted and recorded in "
            "a heal manifest; undo with --doctor-restore-last."
        ),
    )
    parser.add_argument(
        "--doctor-restore-last",
        action="store_true",
        help=(
            "Undo the most recent destructive heal: restore the "
            "library-index and watchlist snapshots named in the newest "
            "heal manifest and move quarantined cache entries back."
        ),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "With --reorganize: execute the planned moves instead of just "
            "listing them."
        ),
    )
    parser.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="With --update-all or --scan-library: descend into subdirectories",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "With --update-all: report what would be updated, skipped, or "
            "is up to date, without downloading any new chapters"
        ),
    )
    parser.add_argument(
        "--skip-complete",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=(
            "With --update-library / --update-all: skip stories whose "
            "index status is Complete, Completed, or Abandoned (saves "
            "the remote probe). Default: on. Pass --no-skip-complete "
            "to probe every story regardless of status. --force-recheck "
            "implies --no-skip-complete for that run."
        ),
    )
    parser.add_argument(
        "--probe-workers",
        type=int,
        default=5,
        metavar="N",
        help=(
            "Concurrent chapter-count probes during --update-all "
            "(default: 5; set to 1 to serialise)"
        ),
    )
    parser.add_argument(
        "--recheck-interval",
        type=int,
        default=0,
        metavar="SECONDS",
        help=(
            "With --update-library: skip stories whose index "
            "last_probed timestamp is within SECONDS of now. Useful "
            "when iterating on a big library — a value like 3600 "
            "makes a second pass minutes later near-instant. "
            "Default: 0 (probe every story)."
        ),
    )
    parser.add_argument(
        "--force-recheck",
        action="store_true",
        help=(
            "With --update-library: ignore --recheck-interval, "
            "--skip-stale-complete, and --skip-complete — probe every "
            "indexed story regardless of TTL or status. The blunt "
            "escape hatch when you suspect the index is wrong."
        ),
    )
    parser.add_argument(
        "--skip-stale-complete",
        type=int,
        default=0,
        metavar="DAYS",
        help=(
            "With --update-library: skip stories that are marked "
            "Complete AND whose file hasn't been touched for at least "
            "DAYS days. Gentler than --skip-complete — a fic completed "
            "yesterday is still probed (author may add an epilogue), "
            "but one untouched for a year stops costing an HTTP probe "
            "each run. Default: 0 (disabled)."
        ),
    )
    parser.add_argument(
        "--refetch-all",
        action="store_true",
        help=(
            "During updates, re-download every chapter from upstream "
            "instead of merging newly-downloaded chapters with the "
            "ones already in your existing file. Use when you suspect "
            "an author silently revised old chapters — the default "
            "merge-in-place reuses the existing file's chapter bodies."
        ),
    )
    parser.add_argument(
        "--merge-series",
        action="store_true",
        help=(
            "When given an AO3 series URL, download every work and combine "
            "them into a single file instead of one file per work. Each work "
            "is rendered as a title chapter followed by its own chapters."
        ),
    )
    parser.add_argument(
        "-a",
        "--author",
        metavar="URL",
        help=(
            "Download all stories from an author page "
            "(e.g. https://www.fanfiction.net/u/123/Name, "
            "https://ficwad.com/a/Name)"
        ),
    )
    parser.add_argument(
        "--extract",
        metavar="URL",
        help=(
            "Print the list of fic URLs found at any list page "
            "(author profile, AO3 series/tag/search, FFN community, "
            "Wattpad reading list) as TSV — url, title, author, "
            "words — to stdout, then exit. No download."
        ),
    )
    parser.add_argument(
        "--bulk",
        metavar="URL",
        help=(
            "Like --extract, but download every fic the page lists. "
            "Use --max-results N to cap, e.g. on a popular AO3 tag "
            "with thousands of works."
        ),
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=0,
        metavar="N",
        help=(
            "Truncate --extract / --bulk to the first N works (0 "
            "means no cap). Pagination still walks every page until "
            "N is reached or results run out."
        ),
    )
    all_formats = sorted(EXPORTERS) + ["audio"]
    parser.add_argument(
        "-f",
        "--format",
        choices=all_formats,
        default=None,
        help="Output format (default: epub, or inferred from --update file)",
    )
    parser.add_argument(
        "--speech-rate",
        type=int,
        default=0,
        metavar="PCT",
        help=(
            "Audiobook speech rate delta, integer percent "
            "(e.g. -20 = 20%% slower, +30 = 30%% faster). Default: 0."
        ),
    )
    parser.add_argument(
        "--attribution",
        choices=["builtin", "fastcoref", "booknlp", "llm"],
        default="builtin",
        help=(
            "Audiobook speaker attribution backend. 'builtin' is the "
            "default regex parser. 'fastcoref' and 'booknlp' are optional "
            "neural models you must pip-install separately — see "
            "`ficary --install-attribution BACKEND`. 'llm' sends each "
            "chapter to a local Ollama model or a remote AI service "
            "(see --llm-provider / --llm-model / --llm-api-key)."
        ),
    )
    parser.add_argument(
        "--attribution-model-size",
        choices=["small", "big"],
        default=None,
        help=(
            "Size variant for attribution backends that offer them "
            "(BookNLP: 'small' ~150 MB or 'big' ~1 GB). Ignored "
            "for 'builtin', 'fastcoref', and 'llm'."
        ),
    )
    parser.add_argument(
        "--llm-provider",
        # The same list as attribution.LLM_PROVIDERS and the AI settings
        # window (a test holds the three together). Written out here so
        # that building the parser does not load the attribution module.
        choices=["ollama", "openai", "anthropic", "claude-code", "openai-compatible"],
        default=None,
        help=(
            "AI provider when --attribution=llm. 'ollama' is local and "
            "needs no API key; 'openai' / 'anthropic' / 'openai-compatible' "
            "use the provider's HTTPS API. 'claude-code' runs the Claude "
            "Code program installed on this computer, on the Claude plan "
            "it is signed in to, and needs no API key. Defaults to the "
            "GUI pref or 'ollama' if unset."
        ),
    )
    parser.add_argument(
        "--llm-model",
        default=None,
        metavar="MODEL",
        help=(
            "AI model identifier — e.g. 'llama3.1:8b' for Ollama, "
            "'gpt-4o-mini' for OpenAI, 'claude-haiku-4-5' for Anthropic, "
            "'sonnet' or 'haiku' for Claude Code. Defaults to the GUI "
            "pref; for Claude Code, to what AI settings keeps for it, "
            "or 'sonnet'."
        ),
    )
    parser.add_argument(
        "--llm-api-key",
        default=None,
        metavar="KEY",
        help=(
            "API key for the chosen AI provider. Falls back to env "
            "vars OPENAI_API_KEY / ANTHROPIC_API_KEY / OPENROUTER_API_KEY "
            "when this flag is omitted, then to the GUI pref. Ignored "
            "for Ollama and for Claude Code."
        ),
    )
    parser.add_argument(
        "--llm-endpoint",
        default=None,
        metavar="URL",
        help=(
            "Override the AI provider's base URL. Useful for "
            "self-hosted Ollama on another machine, or any "
            "OpenAI-compatible endpoint (Groq, OpenRouter, vLLM, ...). "
            "For Claude Code it is the path to the claude program, "
            "when it is not found by itself."
        ),
    )
    parser.add_argument(
        "--llm-timeout-s",
        default=None,
        type=int,
        metavar="SECONDS",
        help=(
            "Per-request timeout for LLM calls. Bump to 600-900 if a "
            "14B model on CPU or partial-GPU offload is timing out on "
            "long chapters. Falls back to the GUI pref, then the env "
            "var FICARY_LLM_TIMEOUT_S, then 300s."
        ),
    )
    parser.add_argument(
        "--tts-providers",
        default=None,
        metavar="LIST",
        help=(
            "Comma-separated list of TTS providers to draw voices "
            "from when synthesising audiobooks (default: all "
            "installed providers). Choices: 'edge', 'piper', 'server' (set FICARY_VOICE_SERVER). The "
            "voice catalog the VoiceMapper picks from is the union "
            "of every listed provider, filtered per-character by the "
            "accent map and detected gender."
        ),
    )
    parser.add_argument(
        "--install-piper",
        action="store_true",
        help=(
            "Download and install the Piper TTS binary into ficary's "
            "managed dir, then exit. Voice models download lazily on "
            "first use of each Piper voice."
        ),
    )
    parser.add_argument(
        "--install-attribution",
        choices=["fastcoref", "booknlp"],
        default=None,
        metavar="BACKEND",
        help="Install an optional attribution backend and exit.",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Output directory (default: current directory, or --update file's dir)",
    )
    parser.add_argument(
        "-n",
        "--name",
        default=DEFAULT_TEMPLATE,
        metavar="TEMPLATE",
        help=(
            "Filename template (default: '%(default)s'). "
            "See --help footer for available placeholders."
        ),
    )
    parser.add_argument(
        "--delay-min",
        type=float,
        default=None,
        metavar="SEC",
        help=(
            "Override the adaptive (AIMD) inter-chapter delay with a fixed "
            "random range. By default the scraper starts fast and only "
            "slows down if the site returns 429/503 (FFN holds a steady "
            "6s/chapter; see --fichub for a faster path)."
        ),
    )
    parser.add_argument(
        "--delay-max",
        type=float,
        default=None,
        metavar="SEC",
        help="Upper end of the fixed delay range when --delay-min is set.",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=5,
        help="Maximum retries per request on rate-limit or error (default: 5)",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=None,
        metavar="N",
        help=(
            "Pause ~60s after every N chapter fetches "
            "(default: disabled — FFN now uses a steady 6s/chapter). "
            "Use 0 to disable."
        ),
    )
    parser.add_argument(
        "--chapters",
        metavar="SPEC",
        help=(
            "Restrict download to specific chapters. "
            "SPEC is a comma-separated list of single chapters and/or "
            "ranges. Examples: '1-5', '1,3,5', '1-5,10', '20-', '-3'. "
            "'20-' means chapter 20 through the end; '-3' means 1 through 3."
        ),
    )
    parser.add_argument(
        "--use-wayback",
        action="store_true",
        help=(
            "If a story 404s or the site keeps failing, try fetching "
            "the latest archive.org snapshot instead. Useful for deleted "
            "fics and during site outages."
        ),
    )
    parser.add_argument(
        "--cf-solve",
        action="store_true",
        help=(
            "On a stubborn Cloudflare challenge (e.g. AO3 'shields up'), "
            "open a real Chromium window via Playwright to clear the "
            "challenge and inject the resulting cookies into the scraper "
            "session. Solved cookies are cached on disk for 24h so "
            "subsequent runs reuse them without re-invoking the browser. "
            "Set FICARY_CF_SOLVE_HEADLESS=1 to run it hidden (less "
            "reliable). Requires the 'cf-solve' extra: "
            "pip install 'ficary[cf-solve]' && playwright install chromium."
        ),
    )
    parser.add_argument(
        "--fichub",
        action="store_true",
        help=(
            "For fanfiction.net, try FicHub's shared cache first "
            "(https://fichub.net) and re-ingest its EPUB instead of "
            "crawling FFN chapter-by-chapter. One request for the whole "
            "fic vs the ~6s/chapter rate limit. FicHub's copy can lag "
            "the source, so this is for first-time downloads, not "
            "updates; it falls back to a direct scrape on any miss."
        ),
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable chapter caching (re-download everything)",
    )
    parser.add_argument(
        "--chyoa-max-depth",
        type=int,
        default=None,
        metavar="N",
        help=(
            "For Chyoa (interactive CYOA) downloads, cap how deep the "
            "tree walker descends from the entry URL. 0 = entry "
            "chapter only, 1 = entry + immediate children, etc. "
            "Omit for an unbounded walk. Skipped branches are logged "
            "by URL so nothing is silently hidden."
        ),
    )
    parser.add_argument(
        "--webnovel-cookie",
        type=str,
        default=None,
        metavar="COOKIE",
        help=(
            "For webnovel.com, a logged-in browser 'Cookie:' header "
            "string (e.g. 'a=1; b=2'). Lets you download chapters your "
            "account has personally unlocked; without it only free "
            "chapters are fetched and locked ones become placeholders. "
            "Reads $FICARY_WEBNOVEL_COOKIE if the flag is omitted. Note: "
            "downloading purchased chapters is for personal backup and is "
            "against webnovel's terms; coins are never spent."
        ),
    )
    parser.add_argument(
        "--ao3-cookie",
        type=str,
        default=None,
        metavar="COOKIE",
        help=(
            "For AO3, a logged-in browser 'Cookie:' header string. Lets you "
            "download restricted / Archive-locked works and your own private "
            "bookmarks and marked-for-later. Also carries a cf_clearance "
            "cookie past Cloudflare's 'shields up' challenge (pair it with "
            "--ao3-user-agent). Reads $FICARY_AO3_COOKIE if the flag is "
            "omitted."
        ),
    )
    parser.add_argument(
        "--ao3-user-agent",
        type=str,
        default=None,
        metavar="UA",
        help=(
            "For AO3, the browser User-Agent to pin alongside --ao3-cookie. "
            "When AO3 has Cloudflare shields up, a cf_clearance cookie only "
            "validates if the User-Agent matches the browser that solved the "
            "challenge, so copy both from the same browser session. Reads "
            "$FICARY_AO3_USER_AGENT if the flag is omitted."
        ),
    )
    parser.add_argument(
        "--scribblehub-cookie",
        type=str,
        default=None,
        metavar="COOKIE",
        help=(
            "For scribblehub.com, a browser 'Cookie:' header string. "
            "Carries the Cloudflare clearance cookie so fetches get past "
            "the challenge, and, when logged in, unlocks members-only and "
            "mature chapters. Reads $FICARY_SCRIBBLEHUB_COOKIE if the flag "
            "is omitted."
        ),
    )
    parser.add_argument(
        "--subscribestar-cookie",
        type=str,
        default=None,
        metavar="COOKIE",
        help=(
            "For subscribestar.adult, a logged-in browser 'Cookie:' header "
            "string. Required — the post feed is subscriber-only. Reads "
            "$FICARY_SUBSCRIBESTAR_COOKIE if the flag is omitted."
        ),
    )
    parser.add_argument(
        "--storiesonline-cookie",
        type=str,
        default=None,
        metavar="COOKIE",
        help=(
            "For storiesonline.net, a 'Cookie:' header string from a browser "
            "signed in to a StoriesOnline account (a free one is enough). "
            "Without it the site shows only the start of a story. Reads "
            "$FICARY_STORIESONLINE_COOKIE if the flag is omitted."
        ),
    )
    parser.add_argument(
        "--subscribestar-story",
        type=str,
        default=None,
        metavar="TITLE",
        help=(
            "With a SubscribeStar creator URL, download every 'Pt.N' post "
            "whose title matches TITLE and merge them into one work in part "
            "order (each post's linked Google Doc is the chapter text). "
            "E.g. --subscribestar-story \"From Soccer to Sucker\" "
            "https://subscribestar.adult/<creator>"
        ),
    )
    parser.add_argument(
        "--hr-as-stars",
        action="store_true",
        help=(
            "Mark scene breaks clearly. In HTML/EPUB/TXT output, each "
            "<hr/> becomes a centred '* * *' marker. In audio (-f audio) "
            "output, every scene divider — <hr/> tags plus text-based "
            "dividers like '---', '* * *', 'oOo' — is replaced with a "
            "1.5-second silence clip instead of being read aloud as "
            "'asterisk asterisk asterisk'."
        ),
    )
    parser.add_argument(
        "--html-style",
        choices=HTML_STYLES,
        default=DEFAULT_HTML_STYLE,
        help=(
            "HTML title-page layout (HTML output only). 'modern' (default) "
            "renders a heading over a metadata table; 'classic' reproduces "
            "the flat 'Label: value' paragraph layout and bare page title "
            "of legacy browser fanfic downloaders. Chapter text is identical "
            "either way."
        ),
    )
    parser.add_argument(
        "--chapter-notes",
        choices=CHAPTER_NOTES_MODES,
        default=DEFAULT_CHAPTER_NOTES,
        help=(
            "What to do with a site's structured per-chapter note blocks "
            "(AO3's Chapter Summary / Notes / End Notes). 'keep' (default) "
            "leaves them inline; 'collapse' tucks each behind a collapsed "
            "disclosure in HTML output (other formats keep them); 'omit' "
            "drops them everywhere, including audiobook narration — note "
            "that in-text footnote links pointing into a removed End Notes "
            "block will have no target."
        ),
    )
    parser.add_argument(
        "--strip-notes",
        action="store_true",
        help=(
            "Remove paragraphs that start with 'A/N', \"Author's Note\", etc. "
            "Applies to every output format including audio. Heuristic — "
            "catches the common FFN pattern; AO3's structured notes are "
            "already excluded at scrape time."
        ),
    )
    parser.add_argument(
        "--llm-strip-notes",
        action="store_true",
        help=(
            "Pair with --strip-notes to send each top-level paragraph the "
            "regex pass kept through the configured AI model (--llm-provider / "
            "--llm-model / --llm-api-key, or the app's AI settings) for a "
            "second-pass A/N decision. Catches outros that don't trip the "
            "regex's keyword gate and shout-outs buried mid-chapter. "
            "Costs one AI request per chapter — local Ollama is free but "
            "slow, OpenAI/Anthropic charge per token. Off by default. "
            "Results are cached per story so re-exports don't re-spend."
        ),
    )
    parser.add_argument(
        "--send-to-kindle",
        metavar="EMAIL",
        help=(
            "After each successful download, email the exported file to "
            "EMAIL. Configure SMTP via SMTP_HOST / SMTP_USER / SMTP_PASSWORD "
            "(and optional SMTP_PORT / SMTP_FROM). EMAIL must be on Amazon's "
            "approved personal-document list for Kindle delivery."
        ),
    )
    parser.add_argument(
        "--send-to-abs",
        action="store_true",
        help=(
            "After a successful audiobook (-f audio) render, upload the "
            "M4B to an Audiobookshelf server. Configure ABS_URL / "
            "ABS_TOKEN (and ABS_LIBRARY_ID / ABS_FOLDER_ID) in the "
            "environment or GUI preferences. Run --abs-list-libraries "
            "to find the library and folder ids."
        ),
    )
    parser.add_argument(
        "--abs-library",
        metavar="ID",
        help="Audiobookshelf library id to upload into (overrides ABS_LIBRARY_ID).",
    )
    parser.add_argument(
        "--abs-folder",
        metavar="ID",
        help="Audiobookshelf folder id within the library (overrides ABS_FOLDER_ID).",
    )
    parser.add_argument(
        "--abs-list-libraries",
        action="store_true",
        help=(
            "List the Audiobookshelf server's libraries and their folder "
            "ids, then exit. Uses ABS_URL / ABS_TOKEN."
        ),
    )
    parser.add_argument(
        "--clean-cache",
        action="store_true",
        help="Remove cached chapters after successful export",
    )
    parser.add_argument(
        "-s",
        "--search",
        metavar="QUERY",
        help="Search for stories matching QUERY (see --site to pick FFN, AO3, Royal Road, or Literotica)",
    )
    parser.add_argument(
        "--site",
        choices=["ffn", "ao3", "royalroad", "literotica", "wattpad", "erotica"],
        default="ffn",
        help=(
            "Which site to search (default: ffn). Literotica's public "
            "search is JS-only, so --site literotica browses "
            "tags.literotica.com/<tag> instead. --site erotica fans out "
            "across every erotica archive at once (scope with "
            "--erotica-site, browse kinks with --tags)."
        ),
    )
    # Search filters (only apply when --search is used). Values accepted
    # depend on --site; see the search module for the full tables.
    from .search import (
        FFN_GENRE, FFN_WORDS, AO3_RATING, AO3_SORT,
        RR_ORDER_BY,
    )
    parser.add_argument(
        "--rating",
        metavar="R",
        help=(
            "Rating filter. FFN: K, K+, T, M, K-T. "
            f"AO3: {', '.join(k for k in AO3_RATING if k != 'all')}."
        ),
    )
    parser.add_argument(
        "--language",
        metavar="LANG",
        help=(
            "Language filter. FFN: english, spanish, french, german, ... "
            "AO3: ISO code (e.g. en, fr)."
        ),
    )
    parser.add_argument(
        "--status",
        metavar="S",
        help=(
            "Completion status: in-progress, complete "
            "(mapped to AO3's 'complete' field automatically). Royal "
            "Road also takes hiatus, dropped, inactive and stub."
        ),
    )
    parser.add_argument(
        "--genre",
        metavar="G",
        help=f"FFN-only: {', '.join(list(FFN_GENRE)[1:8])}, ... (see search.FFN_GENRE)",
    )
    parser.add_argument(
        "--genre2",
        metavar="G",
        help="FFN-only: second genre (AND filter). Same values as --genre.",
    )
    parser.add_argument(
        "--min-words",
        metavar="N",
        help=f"FFN-only word-count bucket: {', '.join(list(FFN_WORDS)[1:])}",
    )
    parser.add_argument(
        "--crossover",
        metavar="X",
        help="Crossover filter: any, only, exclude",
    )
    parser.add_argument(
        "--match",
        metavar="M",
        help="FFN-only: match keywords in title or summary (any, title, summary)",
    )
    parser.add_argument(
        "--sort",
        metavar="S",
        help=(
            f"Sort order. FFN: updated, published, reviews, favorites, "
            f"follows. AO3: {', '.join(list(AO3_SORT)[:4])}, ... "
            "Erotica fan-out: date (newest first; sites without listing "
            "dates sort after the dated block)."
        ),
    )
    parser.add_argument(
        "--tags",
        metavar="T[,T...]",
        help=(
            "Erotica fan-out only: comma-separated kink tags "
            "(e.g. femdom,feet). Works without --search — the tags are "
            "the browse target, exactly like the GUI tag picker."
        ),
    )
    parser.add_argument(
        "--erotica-site",
        metavar="SLUG",
        help=(
            "Erotica fan-out only: restrict to one site slug "
            "(literotica, mousepad, mcstories, ...). Default: all sites."
        ),
    )
    parser.add_argument(
        "--fandom",
        metavar="NAME",
        help=(
            "AO3: filter by fandom name(s). FFN: browse a fandom's own "
            "listing (enables the --ffn-* fandom filters; the category "
            "is auto-detected unless --ffn-category is given)"
        ),
    )
    parser.add_argument(
        "--ffn-category",
        metavar="CAT",
        help=(
            "FFN fandom-browse category (anime, book, cartoon, comic, "
            "game, misc, movie, play, tv) — skips auto-detection when "
            "the fandom name exists in more than one category"
        ),
    )
    parser.add_argument(
        "--word-count",
        metavar="RANGE",
        help="AO3-only word-count range, e.g. '<5000', '>10000', '1000-5000'",
    )
    parser.add_argument(
        "--character",
        metavar="NAME",
        help="AO3-only: filter by character name(s)",
    )
    parser.add_argument(
        "--relationship",
        metavar="NAME",
        help="AO3-only: filter by relationship tag(s)",
    )
    parser.add_argument(
        "--ao3-category",
        metavar="CAT",
        help="AO3-only relationship category: gen, f/m, m/m, f/f, multi, other",
    )
    parser.add_argument(
        "--ao3-freeform",
        metavar="TAG",
        help="AO3-only: additional free-form tag(s) (comma-separated)",
    )
    parser.add_argument(
        "--single-chapter",
        action="store_true",
        help="AO3-only: one-shots only",
    )
    parser.add_argument(
        "--ao3-warning",
        metavar="W",
        help=(
            "AO3-only Archive Warning: none apply, creator chose not to "
            "warn, graphic violence, major character death, rape/non-con, "
            "underage."
        ),
    )
    parser.add_argument(
        "--ao3-title", metavar="TEXT", help="AO3-only: match the work title",
    )
    parser.add_argument(
        "--ao3-creator", metavar="NAME", help="AO3-only: match the author/creator",
    )
    parser.add_argument(
        "--ffn-time",
        metavar="T",
        help=(
            "FFN fandom-browse time range: updated 24h / 1 week / 1 month / "
            "6 months / 1 year (or published 24h / 1 week / ...)."
        ),
    )
    parser.add_argument(
        "--ffn-characters",
        metavar="NAMES",
        help=(
            "FFN fandom-browse: up to 4 character names (comma-separated), "
            "resolved against the chosen fandom. Requires a fandom."
        ),
    )
    parser.add_argument(
        "--ffn-world", metavar="NAME",
        help="FFN fandom-browse: world/verse name (requires a fandom).",
    )
    parser.add_argument(
        "--ffn-exclude-genre", metavar="G",
        help="FFN fandom-browse: exclude a genre. Same values as --genre.",
    )
    parser.add_argument(
        "--ffn-exclude-characters", metavar="NAMES",
        help="FFN fandom-browse: up to 2 character names to exclude (comma-sep).",
    )
    parser.add_argument(
        "--ffn-exclude-world", metavar="NAME",
        help="FFN fandom-browse: world/verse name to exclude.",
    )
    parser.add_argument(
        "--ffn-pairing",
        action="store_true",
        help=(
            "FFN fandom-browse: require the selected characters to be a "
            "pairing (relationship)."
        ),
    )
    parser.add_argument(
        "--rr-type",
        metavar="T",
        help="Royal Road-only story type: original / fanfiction / any",
    )
    parser.add_argument(
        "--rr-order-by",
        metavar="SORT",
        help=f"Royal Road-only sort: {', '.join(RR_ORDER_BY)}",
    )
    parser.add_argument(
        "--rr-tags",
        metavar="TAGS",
        help=(
            "Royal Road-only: comma-separated tags, as the slugs Royal "
            "Road's own addresses use (e.g. 'progression,magic')"
        ),
    )
    parser.add_argument(
        "--rr-genres",
        metavar="GENRES",
        help=(
            "Royal Road-only: comma-separated genres by name (e.g. "
            "'Fantasy,Sci-fi'). A search takes several; a list "
            "(--rr-list) takes one. See search.RR_GENRES for them all."
        ),
    )
    parser.add_argument(
        "--rr-warnings",
        metavar="WARN",
        help=(
            "Royal Road-only: comma-separated content warnings required "
            "(e.g. 'Profanity,Graphic Violence'). See search.RR_WARNINGS."
        ),
    )
    parser.add_argument(
        "--rr-min-words",
        metavar="N",
        help=(
            "Royal Road-only: minimum word count. Royal Road counts in "
            "pages, so this is sent as pages at 275 words to the page."
        ),
    )
    parser.add_argument(
        "--rr-max-words",
        metavar="N",
        help="Royal Road-only: maximum word count, sent as pages the same way",
    )
    parser.add_argument(
        "--rr-min-pages",
        metavar="N",
        help="Royal Road-only: minimum page count",
    )
    parser.add_argument(
        "--rr-max-pages",
        metavar="N",
        help="Royal Road-only: maximum page count",
    )
    parser.add_argument(
        "--rr-min-rating",
        metavar="R",
        help="Royal Road-only: minimum average rating (0.0-5.0)",
    )
    parser.add_argument(
        "--lit-category",
        metavar="CAT",
        help=(
            "Literotica-only: browse one of Literotica's top-level "
            "categories instead of a query tag (e.g. 'Loving Wives', "
            "'Sci-Fi & Fantasy'). See search.LIT_CATEGORIES."
        ),
    )
    parser.add_argument(
        "--rr-list",
        metavar="LIST",
        help=(
            "Royal Road-only: browse one of Royal Road's lists instead "
            "of searching. Options: best rated / trending / ongoing "
            "fictions / complete / popular this week / latest updates / "
            "newest fictions / rising stars / writathon. A list takes one "
            "genre (--rr-genres) and no other filter, and it can't be "
            "searched: given --search as well, the title search runs "
            "and the list is not used."
        ),
    )
    parser.add_argument(
        "--lit-page",
        type=int,
        metavar="N",
        help="Literotica-only: which page of tag results to fetch (default 1)",
    )
    parser.add_argument(
        "--wp-mature",
        choices=["any", "exclude", "only"],
        default=None,
        help=(
            "Wattpad-only: filter by mature flag. 'exclude' drops mature "
            "results, 'only' keeps just mature."
        ),
    )
    parser.add_argument(
        "--wp-completed",
        choices=["any", "complete", "in-progress"],
        default=None,
        help="Wattpad-only: filter by completion state.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=25,
        metavar="N",
        help="Minimum search results to fetch (default 25). Pages keep "
             "loading until N is reached or the site runs out.",
    )
    parser.add_argument(
        "--start-page",
        type=int,
        default=1,
        metavar="P",
        help="Results page to start from (default 1). Useful for scripted "
             "'load more' workflows that want to pick up where a previous "
             "run left off.",
    )
    parser.add_argument(
        "-w",
        "--watch",
        action="store_true",
        help=(
            "Watch clipboard for fanfiction URLs and download automatically "
            "(requires pyperclip: pip install ficary[clipboard])"
        ),
    )

    # --- Watchlist / notifications -----------------------------------------
    # `--watchlist-*` is a separate namespace from `-w/--watch` (clipboard)
    # on purpose: they're unrelated features and sharing the prefix would
    # trip argparse's abbreviation matching.
    watch_group = parser.add_argument_group(
        "watchlist",
        "Subscribe to stories, authors, or saved searches and receive "
        "Pushover/Discord/email alerts when they change. See --watchlist-* "
        "flags below.",
    )
    watch_group.add_argument(
        "--watchlist-add",
        metavar="URL",
        help=(
            "Add a watch for URL. Auto-detects story vs author from the URL; "
            "use --watchlist-label / --watchlist-channel to customise."
        ),
    )
    watch_group.add_argument(
        "--watchlist-add-search",
        nargs=2,
        metavar=("SITE", "QUERY"),
        help=(
            "Add a saved-search watch. SITE is one of ffn/ao3/royalroad/"
            "literotica/wattpad; QUERY is the search string. Pair with "
            "--watchlist-label for a friendly name."
        ),
    )
    watch_group.add_argument(
        "--watchlist-label",
        metavar="LABEL",
        help="Display label for the watch being added (optional).",
    )
    watch_group.add_argument(
        "--watchlist-auto-download",
        action="store_true",
        help=(
            "On the watch being added: when an update is detected, also "
            "download and export it (into the library if the story is "
            "already tracked, else the default output dir) and include "
            "the saved path in the alert. Off by default (notify-only)."
        ),
    )
    watch_group.add_argument(
        "--watchlist-channel",
        action="append",
        metavar="CHANNEL",
        help=(
            "Notification channel to enable on the watch being added: "
            "pushover, discord, or email. Repeat for multiple channels. "
            "If omitted, every configured channel is used."
        ),
    )
    watch_group.add_argument(
        "--watchlist-list",
        action="store_true",
        help="List all watches with their id, type, target, and status.",
    )
    watch_group.add_argument(
        "--watchlist-remove",
        metavar="ID",
        help="Remove a watch by id (or unambiguous id prefix).",
    )
    watch_group.add_argument(
        "--watchlist-run",
        action="store_true",
        help=(
            "Poll every enabled watch once and dispatch notifications for "
            "new items. Suitable for cron / Windows Task Scheduler."
        ),
    )
    watch_group.add_argument(
        "--watchlist-test",
        metavar="CHANNEL",
        help=(
            "Send a test notification through CHANNEL (pushover, discord, "
            "or email) using the currently-configured credentials."
        ),
    )

    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable debug logging"
    )
    return parser


def _handle_install_attribution(backend: str) -> int:
    """Install an optional attribution backend and return an exit code."""
    from . import attribution as _attr

    reason = _attr.install_unsupported_reason(backend)
    if reason:
        # Running as a frozen PyInstaller .exe — surface the
        # explanation rather than attempting a doomed subprocess.
        print(reason)
        return 1
    print(f"Installing {backend} (this may take a minute)...")
    if _attr.install(backend, log_callback=print):
        print(f"\n{backend} installed successfully.")
        return 0
    print(f"\nFailed to install {backend}.")
    return 1


def _is_search_mode(args: argparse.Namespace) -> bool:
    """Return True if the args request an interactive search.

    Most searches need --search, but several flags stand in for a
    free-text query on their own: RR list browse, RR filter-only
    browse (tags/genres/warnings/bounds), and Literotica category.
    """
    rr_filter_only = any(
        getattr(args, attr, None)
        for attr in (
            "rr_list", "rr_tags", "rr_genres", "rr_warnings",
            "rr_min_words", "rr_max_words", "rr_min_pages",
            "rr_max_pages", "rr_min_rating",
        )
    )
    # Erotica browse modes that need no free-text query: a tag pick
    # (the tags ARE the target) or a bare per-site browse
    # (--erotica-site alone = "show me that site's listing").
    erotica_tag_browse = (
        getattr(args, "site", "") == "erotica"
        and (
            getattr(args, "tags", None)
            or getattr(args, "erotica_site", None)
        )
    )
    return bool(
        args.search or rr_filter_only or erotica_tag_browse
        or getattr(args, "lit_category", None)
    )


def _handle_update_file(args: argparse.Namespace) -> int:
    """Single-file --update: read source URL, download new chapters, re-export."""
    update_path = Path(args.update)
    # ``extract_source_url`` raises ``FileNotFoundError`` for a missing
    # path and ``ValueError`` when the file isn't an ficary export. Both
    # were uncaught before, so a typo or a non-ficary file produced a
    # raw traceback instead of a one-line error. ``count_chapters``
    # can raise ``OSError`` on a corrupt EPUB. Surface each as a
    # structured one-liner and exit non-zero so scripts can branch.
    try:
        url = extract_source_url(update_path)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(
            f"Error: could not read source URL from "
            f"{update_path.name}: {exc}",
            file=sys.stderr,
        )
        return 1
    try:
        existing_chapters = count_chapters(update_path)
    except (OSError, ValueError) as exc:
        print(
            f"Error: could not count chapters in "
            f"{update_path.name}: {exc}",
            file=sys.stderr,
        )
        return 1
    if args.format is None:
        args.format = _FMT_MAP.get(update_path.suffix.lower(), "epub")
    if args.output is None:
        args.output = str(update_path.parent)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        ok = _download_one(
            url, args, output_dir,
            update_path=update_path,
            existing_chapters=existing_chapters,
        )
    except KeyboardInterrupt:
        print("\nCancelled. Re-run the same command to resume.")
        return 130
    return 0 if ok else 1


def _collect_urls(args: argparse.Namespace) -> list[str]:
    """Gather story URLs from positional args and --batch file."""
    urls = list(args.url) if args.url else []
    if args.batch:
        urls.extend(_read_batch_file(args.batch))
    return urls


def _expand_author_and_series_urls(
    urls: list[str], args: argparse.Namespace,
) -> list[str]:
    """Resolve any author-page or series-page URLs into per-story URLs.

    Each author URL expands to the author's own-stories list; each
    AO3/Literotica series URL expands to its constituent works; each
    forum-section URL expands to the section's story threads (a board
    address with no section in it prints the section list and exits,
    since it names no stories to download).
    Raises SystemExit on fetch failure — the caller treats these as
    fatal because the user explicitly asked for a collection.
    """
    expanded: list[str] = []
    for url in urls:
        if _is_author_url(url):
            try:
                author_name, story_urls = _scrape_author_stories(url, args)
            except NotImplementedError as exc:
                print(f"Author-page listings aren't supported for {url}: {exc}",
                      file=sys.stderr)
                sys.exit(1)
            except (RateLimitError, CloudflareBlockError, StoryNotFoundError) as exc:
                print(f"Error fetching author page {url}: {exc}", file=sys.stderr)
                sys.exit(1)
            if not story_urls:
                print(f"No stories found on author page: {url}", file=sys.stderr)
                sys.exit(1)
            print(f"Author: {author_name}")
            print(f"Found {len(story_urls)} stories.")
            expanded.extend(story_urls)
        elif _is_forum_url(url):
            from .sites import detect_scraper

            if not detect_scraper(url)().parse_forum_id(url):
                # The address names the board, not a section. Show what's
                # there and stop; guessing a section would download
                # thousands of threads the user never named.
                _print_forum_sections(url, args)
                sys.exit(0)
            try:
                forum_name, works = _scrape_forum_works(url, args)
            except NotImplementedError as exc:
                print(f"Forum listings aren't supported for {url}: {exc}",
                      file=sys.stderr)
                sys.exit(1)
            except (RateLimitError, CloudflareBlockError, StoryNotFoundError) as exc:
                print(f"Error listing forum section {url}: {exc}",
                      file=sys.stderr)
                sys.exit(1)
            if not works:
                print(f"No stories found in forum section: {url}",
                      file=sys.stderr)
                sys.exit(1)
            print(f"Section: {forum_name}")
            print(f"Found {len(works)} stories.")
            expanded.extend(w["url"] for w in works)
        elif _is_series_url(url):
            try:
                series_name, work_urls = _scrape_series_works(url, args)
            except (RateLimitError, CloudflareBlockError, StoryNotFoundError) as exc:
                print(f"Error fetching series page {url}: {exc}", file=sys.stderr)
                sys.exit(1)
            if not work_urls:
                print(f"No works found in series: {url}", file=sys.stderr)
                sys.exit(1)
            print(f"Series: {series_name}")
            print(f"Found {len(work_urls)} works.")
            expanded.extend(work_urls)
        else:
            expanded.append(url)
    return expanded


def _run_batch(
    urls: list[str], args: argparse.Namespace, output_dir: Path,
) -> int:
    """Download each URL in turn, printing a per-run summary at the end.

    Single-URL case preserves the original exit-code behaviour
    (0/1 from the one download); multi-URL case always prints a
    summary and exits non-zero if any story failed. Interrupts
    surface as exit code 130 with a partial summary.
    """
    if len(urls) == 1:
        try:
            ok = _download_one(urls[0], args, output_dir)
        except KeyboardInterrupt:
            print("\nCancelled. Re-run the same command to resume.")
            return 130
        return 0 if ok else 1

    succeeded = 0
    failed = 0
    failures: list[str] = []
    try:
        for i, url in enumerate(urls, 1):
            print(f"\n{'='*60}")
            print(f"[{i}/{len(urls)}] {url}")
            print(f"{'='*60}")
            if _download_one(url, args, output_dir):
                succeeded += 1
            else:
                failed += 1
                failures.append(url)
    except KeyboardInterrupt:
        print("\nCancelled.")
        remaining = len(urls) - (succeeded + failed)
        print(f"\n{'='*60}")
        print(
            f"Batch interrupted — {succeeded} succeeded, {failed} failed, "
            f"{remaining} not attempted."
        )
        if failures:
            print("Failed URLs:")
            for u in failures:
                print(f"  {u}")
        return 130

    print(f"\n{'='*60}")
    print(
        f"Batch complete — {succeeded} succeeded, {failed} failed "
        f"out of {len(urls)} total."
    )
    if failures:
        print("Failed URLs:")
        for u in failures:
            print(f"  {u}")
    print(f"{'='*60}")
    return 0 if failed == 0 else 1


# ---------------------------------------------------------------------------
# Watchlist handlers
#
# Each handler is a self-contained exit path: it loads the store, does one
# thing (list / add / remove / poll / test), prints a human-readable result,
# and returns an exit code. None of them return to the regular URL-dispatch
# flow — watchlist commands are their own mode.
# ---------------------------------------------------------------------------

# CLI exit codes. Named so the handlers don't sprinkle 0/1/2 magic integers.
_EXIT_OK = 0
_EXIT_GENERIC_FAILURE = 1
_EXIT_USAGE_ERROR = 2

# How many hex chars of a watch id to show in --watchlist-list. Full ids
# are 32 chars (uuid4().hex); 8 chars is enough to disambiguate in any
# realistic watchlist while staying narrow enough to fit in a terminal.
_WATCHLIST_ID_DISPLAY_CHARS = 8


def _watchlist_channels_from_args(args: argparse.Namespace) -> list[str]:
    """Resolve the channel list for a new watch from ``--watchlist-channel``.

    If the flag was omitted, every supported channel is enabled — the
    user presumably configured the creds they want; letting unused
    channels no-op on missing config is less surprising than a watch
    that silently never notifies.
    """
    from .notifications import ALL_CHANNELS

    requested = args.watchlist_channel or []
    if not requested:
        return list(ALL_CHANNELS)

    valid = set(ALL_CHANNELS)
    cleaned: list[str] = []
    for raw in requested:
        # Accept comma-separated values too — `--watchlist-channel pushover,email`
        # is ergonomically nicer than repeating the flag.
        for chunk in raw.split(","):
            name = chunk.strip().lower()
            if not name:
                continue
            if name not in valid:
                raise ValueError(
                    f"Unknown notification channel: {name!r}. "
                    f"Valid channels: {', '.join(sorted(valid))}."
                )
            if name not in cleaned:
                cleaned.append(name)
    return cleaned


def _handle_watchlist_list() -> int:
    """Print every watch in the store with its type, target, and status."""
    from .watchlist import WatchlistStore

    store = WatchlistStore.load_default()
    watches = store.all()
    if not watches:
        print("Watchlist is empty. Add one with --watchlist-add URL.")
        return _EXIT_OK

    print(f"{len(watches)} watch(es):\n")
    for w in watches:
        short_id = w.id[:_WATCHLIST_ID_DISPLAY_CHARS]
        enabled = "on " if w.enabled else "off"
        channels = ",".join(w.channels) or "(none)"
        last = w.last_checked_at or "never"
        error = f"  ERR: {w.last_error}" if w.last_error else ""
        target = w.target or (f"search: {w.query!r}" if w.type == "search" else "")
        label = w.label or target
        autodl = "  auto-dl" if getattr(w, "auto_download", False) else ""
        print(
            f"  {short_id}  [{enabled}]  {w.type:7s}  {w.site or '-':10s}  "
            f"{label}{autodl}"
        )
        print(
            f"             channels={channels}  last_checked={last}{error}"
        )
    return _EXIT_OK


def _handle_watchlist_add(args: argparse.Namespace) -> int:
    """Add an author or story watch for ``args.watchlist_add``."""
    from .watchlist import (
        VALID_WATCH_TYPES,
        Watch,
        WatchlistStore,
        classify_target,
        site_key_for_url,
    )

    url = args.watchlist_add.strip()
    watch_type = classify_target(url)
    if watch_type is None or watch_type not in VALID_WATCH_TYPES:
        print(
            f"Error: {url!r} is neither a recognised author page nor a "
            "story URL on any supported site.",
            file=sys.stderr,
        )
        return _EXIT_USAGE_ERROR

    try:
        channels = _watchlist_channels_from_args(args)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return _EXIT_USAGE_ERROR

    store = WatchlistStore.load_default()
    watch = Watch(
        type=watch_type,
        site=site_key_for_url(url),
        target=url,
        label=(args.watchlist_label or "").strip(),
        channels=channels,
        auto_download=bool(getattr(args, "watchlist_auto_download", False)),
    )
    store.add(watch)
    print(
        f"Added {watch_type} watch {watch.id[:_WATCHLIST_ID_DISPLAY_CHARS]} "
        f"for {watch.display_label()}"
    )
    return _EXIT_OK


def _handle_watchlist_add_search(args: argparse.Namespace) -> int:
    """Add a saved-search watch from ``args.watchlist_add_search``."""
    from .watchlist import (
        SEARCH_SUPPORTED_SITES,
        WATCH_TYPE_SEARCH,
        Watch,
        WatchlistStore,
    )

    site_raw, query = args.watchlist_add_search
    site = site_raw.strip().lower()
    if site not in SEARCH_SUPPORTED_SITES:
        print(
            f"Error: search watches not supported on {site!r}. "
            f"Supported: {', '.join(SEARCH_SUPPORTED_SITES)}.",
            file=sys.stderr,
        )
        return _EXIT_USAGE_ERROR

    try:
        channels = _watchlist_channels_from_args(args)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return _EXIT_USAGE_ERROR

    store = WatchlistStore.load_default()
    watch = Watch(
        type=WATCH_TYPE_SEARCH,
        site=site,
        target=f"{site} search: {query}",
        label=(args.watchlist_label or "").strip(),
        channels=channels,
        query=query,
        auto_download=bool(getattr(args, "watchlist_auto_download", False)),
    )
    store.add(watch)
    print(
        f"Added search watch {watch.id[:_WATCHLIST_ID_DISPLAY_CHARS]} "
        f"on {site}: {query!r}"
    )
    return _EXIT_OK


def _handle_watchlist_remove(watch_id: str) -> int:
    """Remove the watch matching ``watch_id`` (full id or unambiguous prefix)."""
    from .watchlist import WatchlistStore

    store = WatchlistStore.load_default()
    if store.remove(watch_id):
        print(f"Removed watch {watch_id}.")
        return _EXIT_OK
    print(
        f"No watch matches {watch_id!r}. Use --watchlist-list to see ids.",
        file=sys.stderr,
    )
    return _EXIT_USAGE_ERROR


def make_watch_downloader(prefs):
    """Downloader injected into ``watchlist.run_once`` for watches with
    ``auto_download``: runs the normal download/export pipeline for each
    new item and returns the saved paths (the poll loop appends them to
    the notification). Built on :class:`ficary.jobs.DownloadJob` seeded
    from prefs, so GUI-driven watches honour the same template and
    strip-notes settings as everything else.

    A story already in the library merges in place at its existing path
    and format; anything else is a fresh download into the default
    output/library location. ``check_format_deps`` runs once per poll
    (house convention: fail in seconds, not after a 40-chapter fetch).
    """
    import copy

    from .download_queue import DownloadOutcome, DownloadQueues, outcome_of
    from .exporters import check_format_deps
    from .jobs import DownloadJob
    from .library.index import LibraryIndex
    from .prefs import KEY_FORMAT
    from .sites import canonical_url
    from .watchlist import WATCH_TYPE_STORY

    base_job = DownloadJob.from_prefs()
    base_job.format = prefs.get(KEY_FORMAT) or "epub"
    # Fresh works found by author/search watches are ordinary downloads
    # and belong in the library, routed by the same rules as a manual
    # one. Without this they landed in the process's working directory,
    # unindexed, and adult routing was skipped entirely.
    _apply_library_autosort(base_job)
    check_format_deps(base_job.format)

    def downloader(watch, result) -> list:
        idx = LibraryIndex.load()
        saved: list[Path] = []
        failures: list[str] = []

        def run(url: str) -> None:
            job = copy.deepcopy(base_job)
            update_path = None
            output_dir = Path(job.output or ".")
            for root in idx.library_roots():
                entry = idx.lookup_by_url(Path(root), url)
                if entry and entry.get("relpath"):
                    update_path = Path(root) / entry["relpath"]
                    output_dir = update_path.parent
                    job.format = _FMT_MAP.get(
                        update_path.suffix.lower(), job.format,
                    )
                    break
            def job_fn():
                # Report through the shared outcome type so a joiner
                # gets the saved paths too, instead of having to infer
                # success from a bare return value.
                produced: list[Path] = []
                ok = _download_one(
                    url, job, output_dir,
                    update_path=update_path,
                    on_export=produced.append,
                )
                return DownloadOutcome(
                    ok=bool(ok), saved_paths=[str(p) for p in produced],
                )

            # Route through the process-wide per-site queue rather than
            # downloading inline: that queue is the only cross-job
            # serialiser for a site's rate limit, so an auto-download must
            # go through it or it can hit e.g. FFN concurrently with a
            # manual/library download and trip a captcha ban. The queue is
            # a global classmethod registry shared by the GUI and CLI, so
            # this works under both the GUI poller and `--watchlist-run`.
            # dedupe_key joins an already-queued job for the same story.
            site_name = getattr(_detect_site(url), "site_name", "unknown")
            fut = DownloadQueues.enqueue(
                site_name, job_fn, dedupe_key=canonical_url(url) or url,
            )
            # Block until the queued job settles (propagates its return /
            # exception). The job answers with a DownloadOutcome, so a
            # job this call merely joined still hands back its saved
            # paths and a real success/failure verdict.
            outcome = outcome_of(fut.result())
            if outcome.ok:
                saved.extend(Path(p) for p in outcome.saved_paths)
            else:
                failures.append(url)

        if watch.type == WATCH_TYPE_STORY:
            run(watch.target)
        else:
            # Author/search watches: new_items are the fresh work URLs.
            for url in result.new_items:
                run(url)

        if failures:
            raise RuntimeError(
                "download failed for "
                + ", ".join(failures[:3])
                + (f" (+{len(failures) - 3} more)" if len(failures) > 3 else "")
                + " — see the log for the reason"
            )
        return saved

    return downloader


def _handle_abs_list_libraries() -> int:
    """Print the Audiobookshelf server's libraries + folder ids."""
    from .audiobookshelf import ABSConfigError, list_libraries
    from .prefs import Prefs

    try:
        libraries = list_libraries(Prefs())
    except ABSConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return _EXIT_USAGE_ERROR
    except (OSError, RuntimeError) as exc:
        print(f"Could not reach Audiobookshelf: {exc}", file=sys.stderr)
        return 1
    if not libraries:
        print("No libraries returned by the server.")
        return _EXIT_OK
    print("Audiobookshelf libraries:\n")
    for lib in libraries:
        kind = f" ({lib['mediaType']})" if lib.get("mediaType") else ""
        print(f"  {lib['name']}{kind}")
        print(f"    library id: {lib['id']}")
        for folder in lib["folders"]:
            print(f"    folder id:  {folder['id']}  {folder['fullPath']}")
        print()
    print("Use --abs-library ID (and optionally --abs-folder ID), or set "
          "ABS_LIBRARY_ID / ABS_FOLDER_ID.")
    return _EXIT_OK


def _handle_watchlist_run() -> int:
    """Poll every enabled watch once; print a per-watch summary."""
    from .prefs import Prefs
    from .watchlist import WatchlistStore, run_once

    store = WatchlistStore.load_default()
    if not store.all():
        print("Watchlist is empty — nothing to poll.")
        return _EXIT_OK

    prefs = Prefs()
    downloader = None
    if any(w.auto_download for w in store.all()):
        try:
            downloader = make_watch_downloader(prefs)
        except ImportError as exc:
            print(
                f"Auto-download disabled this run — missing dependency: "
                f"{exc}", file=sys.stderr,
            )
    results = run_once(store, prefs, downloader=downloader)

    any_error = False
    new_total = 0
    for result in results:
        watch = store.get(result.watch_id)
        label = watch.display_label() if watch else result.watch_id[:_WATCHLIST_ID_DISPLAY_CHARS]
        if not result.ok:
            any_error = True
            print(f"  [!] {label}: {result.error}", file=sys.stderr)
            continue
        if result.new_items:
            new_total += len(result.new_items)
            if result.chapter_delta:
                print(
                    f"  [+] {label}: {result.chapter_delta} new chapter"
                    f"{'s' if result.chapter_delta != 1 else ''}"
                )
            else:
                print(f"  [+] {label}: {len(result.new_items)} new item(s)")
        else:
            print(f"  [=] {label}: no change")

    print(
        f"Poll complete — {len(results)} watch(es) checked, "
        f"{new_total} new item(s)."
    )
    return _EXIT_GENERIC_FAILURE if any_error else _EXIT_OK


def _handle_watchlist_test(channel: str) -> int:
    """Send a test notification through ``channel`` via the current creds."""
    from .notifications import (
        ALL_CHANNELS,
        Notification,
        NotificationError,
        dispatch,
    )
    from .prefs import Prefs

    channel = channel.strip().lower()
    if channel not in ALL_CHANNELS:
        print(
            f"Error: unknown channel {channel!r}. "
            f"Valid: {', '.join(ALL_CHANNELS)}.",
            file=sys.stderr,
        )
        return _EXIT_USAGE_ERROR

    prefs = Prefs()
    notification = Notification(
        title="ficary watchlist test",
        message=(
            "If you're reading this, your ficary notification credentials "
            "for this channel are working."
        ),
        url="https://github.com/matalvernaz/ficary",
    )
    # dispatch() catches NotificationError per-channel and returns a list
    # of (channel, message) failures. We still handle the import-time
    # exception class here as a belt-and-braces.
    try:
        delivered, failures = dispatch([channel], notification, prefs)
    except NotificationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return _EXIT_GENERIC_FAILURE

    if failures:
        for ch, reason in failures:
            print(f"  [!] {ch}: {reason}", file=sys.stderr)
        return _EXIT_GENERIC_FAILURE
    print(f"Test notification delivered via {', '.join(delivered)}.")
    return _EXIT_OK


# Exit statuses of ``--check-reader-audio``. A missing sound device gets
# its own, because a build server has none and still needs to tell "the
# library is in the bundle" apart from "the library is missing".
_EXIT_READER_AUDIO_OK = 0
_EXIT_READER_AUDIO_BROKEN = 1
_EXIT_READER_AUDIO_NO_DEVICE = 2


def _handle_check_reader_audio() -> int:
    """Report, one fact per line, whether the reader can play sound.

    The reader only finds out when someone presses Play, and then says
    it in a message box. This puts the same answer on the command line,
    where a release build can check its own bundle and a user can paste
    the result into a bug report.
    """
    from .audio import engine as audio_engine

    def found(yes: bool) -> str:
        return "found" if yes else "NOT found"

    probe = audio_engine.probe_audio()
    print("Reader audio check")
    print(f"  PyOpenAL package: {found(probe.package_found)}")
    if probe.package_found:
        print(f"  OpenAL sound library: {found(probe.library_found)}")
    if probe.library_found:
        print(
            "  Sound output: "
            + ("opened" if probe.device_opened else "could NOT be opened")
        )
    if probe.available:
        print("Result: the reader's app voice and soundscapes can play.")
        return _EXIT_READER_AUDIO_OK
    print(
        "Result: the reader's app voice and soundscapes cannot play. "
        + audio_engine.describe_unavailable(probe.reason, probe.detail)
    )
    if probe.reason == audio_engine.UNAVAILABLE_NO_DEVICE:
        return _EXIT_READER_AUDIO_NO_DEVICE
    return _EXIT_READER_AUDIO_BROKEN


_EXIT_ANNOUNCE_SPOKE = 0
_EXIT_ANNOUNCE_BROKEN = 1
_EXIT_ANNOUNCE_NO_SCREEN_READER = 2


def _handle_check_announcements() -> int:
    """Report whether the app can speak through a screen reader.

    Exit 0: a screen reader is running and was given the test sentence.
    Exit 2: prism works but no screen reader is running (every build
    machine). Exit 1: prism is missing or would not start, which in a
    release build means it was left out of the bundle.
    """
    from . import announce

    result = announce.check()
    print("Screen reader announcement check")
    print(f"  prism speech library: {'working' if result.working else 'NOT working'}")
    if result.backend:
        print(f"  Best voice found: {result.backend}")
    if result.detail:
        print(f"  Detail: {result.detail}")
    if not result.working:
        print(
            "Result: announcements are off. The prism package is missing or "
            "broken; installing the 'announce' optional feature puts it back."
        )
        return _EXIT_ANNOUNCE_BROKEN
    if not result.screen_reader:
        print(
            "Result: no screen reader is running, so announcements are not "
            "spoken. Start one and they will be."
        )
        return _EXIT_ANNOUNCE_NO_SCREEN_READER
    print("Result: your screen reader was sent a test sentence.")
    return _EXIT_ANNOUNCE_SPOKE


def _was_not_already_printed(record: logging.LogRecord) -> bool:
    """Log filter for the console: drop a record whose text the status
    callback has already printed.

    Exporters send each status line to their ``progress`` callback and
    mirror it to the logger, marked ``ui_already_emitted``, so the GUI's
    log file gets it too. On the command line the callback is ``print``
    and the log goes to the same terminal, so without this every such
    line came out twice, and was read out twice by a screen reader.
    """
    return not getattr(record, "ui_already_emitted", False)


def _is_not_a_detail_for_the_log(record: logging.LogRecord) -> bool:
    """Log filter for the console when ``--verbose`` was not given: drop
    a record that is a detail for whoever reads the log afterwards (see
    ``logging_utils.DETAIL_FOR_THE_LOG``), such as the line the Claude
    Code provider logs for every request. With ``--verbose`` those are
    printed: a command-line run writes no log file, so the terminal is
    the only place they can be read.
    """
    from .logging_utils import is_detail_for_the_log

    return not is_detail_for_the_log(record)


def _configure_console_logging(verbose: bool) -> None:
    """Send log messages to the terminal for a command-line run.

    Does what ``logging.basicConfig`` did here, including leaving
    logging alone when something else has already set it up, plus the
    filter that keeps status lines from being printed twice and, unless
    ``verbose``, the one that leaves the log's details out.
    """
    root = logging.getLogger()
    if root.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.addFilter(_was_not_already_printed)
    if not verbose:
        handler.addFilter(_is_not_a_detail_for_the_log)
    root.addHandler(handler)
    root.setLevel(logging.DEBUG if verbose else logging.INFO)


# Options that only change what another command does, and the commands
# they belong to. main() refuses one given without any of them.
_MODIFIERS_AND_THEIR_COMMANDS = (
    ("clear_library", "--clear-library", "--scan-library DIR"),
    ("abandoned_after_days", "--abandoned-after-days", "--scan-library DIR"),
    ("prune", "--prune", "--cache-doctor"),
    ("heal", "--heal", "--library-doctor DIR, --watchlist-doctor or --doctor"),
    ("heal_drop_missing", "--heal-drop-missing", "--library-doctor DIR or --doctor"),
    ("heal_prune_stale", "--heal-prune-stale", "--library-doctor DIR or --doctor"),
    ("heal_drop_watches", "--heal-drop-watches", "--watchlist-doctor or --doctor"),
    ("heal_all", "--heal-all", "--library-doctor DIR, --watchlist-doctor or --doctor"),
    ("apply", "--apply", "--reorganize DIR"),
    ("force_rehash", "--force-rehash", "--populate-hashes DIR"),
    ("mirrors_metadata_only", "--mirrors-metadata-only", "--find-mirrors"),
    ("library_dir", "--library-dir", "--library-find, --library-search, --list-abandoned or --revive-abandoned"),
    ("match_case", "--match-case", "--library-search or --find-in"),
    ("whole_word", "--whole-word", "--library-search or --find-in"),
    ("regex", "--regex", "--library-search or --find-in"),
    ("dry_run", "--dry-run", "-U DIR or --update-library DIR"),
)


def _quiet_unless_verbose(verbose: bool) -> None:
    """Show only warnings while a translation command runs: building the windows for the Alt-letter check logs what the window does as it opens, which would bury the report."""
    if not verbose:
        logging.getLogger().setLevel(logging.WARNING)


def _handle_make_translation(target: str, verbose: bool) -> int:
    """--make-translation: make or refresh the language file, then check it."""
    from . import translation_check

    _quiet_unless_verbose(verbose)
    path, message = translation_check.make_translation(target)
    print(message)
    if path is None:
        return translation_check.EXIT_NO_FILE
    report, why = translation_check.check(str(path))
    if report is None:
        print(why)
        return translation_check.EXIT_NO_FILE
    print()
    print(translation_check.report_text(report))
    return report.exit_status


def _handle_check_translation(target: str, verbose: bool) -> int:
    """--check-translation: say what in a language file needs fixing."""
    from . import translation_check

    _quiet_unless_verbose(verbose)
    report, why = translation_check.check(target)
    if report is None:
        print(why)
        return translation_check.EXIT_NO_FILE
    print(translation_check.report_text(report))
    return report.exit_status


def main(argv: list[str] | None = None) -> None:
    """CLI entry point. Parses args and dispatches to a handler."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    _configure_console_logging(args.verbose)

    if getattr(args, "make_translation", None):
        sys.exit(_handle_make_translation(args.make_translation, args.verbose))
    if getattr(args, "check_translation", None):
        sys.exit(_handle_check_translation(args.check_translation, args.verbose))
    if getattr(args, "check_reader_audio", False):
        sys.exit(_handle_check_reader_audio())
    if getattr(args, "check_announcements", False):
        sys.exit(_handle_check_announcements())

    if getattr(args, "install_attribution", None):
        sys.exit(_handle_install_attribution(args.install_attribution))

    if getattr(args, "install_piper", False):
        from .tts_providers import piper as _piper

        ok = _piper.install_piper_binary(log_callback=lambda m: print(m))
        sys.exit(0 if ok else 1)

    if getattr(args, "abs_list_libraries", False):
        sys.exit(_handle_abs_list_libraries())

    # --- Watchlist modes: all self-contained (no positional URLs) ---
    # Checked before search / library / URL dispatch so none of those
    # paths treats a watchlist flag as "no arguments, show help".
    if getattr(args, "watchlist_list", False):
        sys.exit(_handle_watchlist_list())
    if getattr(args, "watchlist_run", False):
        sys.exit(_handle_watchlist_run())
    if getattr(args, "watchlist_add", None):
        sys.exit(_handle_watchlist_add(args))
    if getattr(args, "watchlist_add_search", None):
        sys.exit(_handle_watchlist_add_search(args))
    if getattr(args, "watchlist_remove", None):
        sys.exit(_handle_watchlist_remove(args.watchlist_remove))
    if getattr(args, "watchlist_test", None):
        sys.exit(_handle_watchlist_test(args.watchlist_test))

    # --- Search mode ---
    if _is_search_mode(args):
        if not args.search:
            args.search = ""
        _handle_search(args)
        return

    # --- Library / bulk modes: each handler owns its own sys.exit ---
    if args.scan_library:
        _handle_scan_library(args)
        return
    if args.reorganize:
        _handle_reorganize(args)
        return
    if args.update_library:
        _handle_update_library(args)
        return
    if args.review_library:
        _handle_review_library(args)
        return
    if args.library_doctor:
        _handle_library_doctor(args)
        return
    if args.library_stats:
        _handle_library_stats(args)
        return
    if args.library_find:
        _handle_library_find(args)
        return
    if args.library_search:
        _handle_library_search(args)
        return
    if args.populate_search:
        _handle_populate_search(args)
        return
    if args.find_in:
        _handle_find_in(args)
        return
    if args.find_mirrors is not None:
        _handle_find_mirrors(args)
        return
    if args.revive_abandoned is not None:
        _handle_revive_abandoned(args)
        return
    if args.list_abandoned:
        _handle_list_abandoned(args)
        return
    if args.cache_doctor:
        _handle_cache_doctor(args)
        return
    if args.populate_hashes:
        _handle_populate_hashes(args)
        return
    if args.scan_edits:
        _handle_scan_edits(args)
        return
    if args.watchlist_doctor:
        _handle_watchlist_doctor(args)
        return
    if args.doctor:
        _handle_full_doctor(args)
        return
    if args.backup_index:
        _handle_backup_index()
        return
    if args.list_backups:
        _handle_list_backups()
        return
    if args.restore_index:
        _handle_restore_index(args)
        return
    if args.doctor_restore_last:
        _handle_doctor_restore_last()
        return
    if args.discard_bad_index:
        _handle_discard_bad_index()
        return
    if args.update_all:
        _handle_update_all(args)
        return
    if args.watch:
        _handle_watch(args)
        return

    # Every command that a modifier belongs to has had its turn above, so
    # a modifier still set here was given without it. It used to fall
    # through to the download path, which read a library folder as a
    # story address and answered "Expected a URL like
    # https://www.fanfiction.net/s/12345 or a numeric ID".
    for dest, flag, partners in _MODIFIERS_AND_THEIR_COMMANDS:
        if getattr(args, dest, None) not in (None, False):
            parser.error(f"{flag} only works together with {partners}.")
    for target in args.url or []:
        # A plain number is a story id (FanFiction.net takes one), whatever
        # folders happen to be where Ficary was started.
        if not target.isdigit() and os.path.isdir(os.path.expanduser(target)):
            parser.error(
                f"{target} is a folder, not a story address. To work on a "
                "library folder, use --scan-library DIR, --update-library DIR, "
                "--library-doctor DIR or -U DIR."
            )

    # --- Single-file --update (not batch) ---
    if args.update:
        if args.batch:
            parser.error("--update and --batch cannot be used together")
        if args.url:
            # _handle_update_file derives the URL from the file's
            # source-url metadata, so any extra positional URLs would
            # be silently ignored. Reject up front so the user doesn't
            # think they kicked off a download alongside the update.
            parser.error(
                "--update accepts only the file argument; pass other URLs "
                "in a separate invocation"
            )
        sys.exit(_handle_update_file(args))

    # --- --extract / --bulk: any list-page URL → list of fic URLs ---
    if args.extract or args.bulk:
        if args.author or args.batch:
            parser.error(
                "--extract / --bulk cannot be combined with "
                "--author or --batch"
            )
        target_url = args.extract or args.bulk
        try:
            label, works = _bulk_extract(target_url, args)
        except NotImplementedError as exc:
            print(f"That page type isn't supported for this site: {exc}",
                  file=sys.stderr)
            sys.exit(1)
        except (RateLimitError, CloudflareBlockError, StoryNotFoundError, ValueError) as exc:
            print(f"Error extracting URL list: {exc}", file=sys.stderr)
            sys.exit(1)
        if args.max_results and args.max_results > 0:
            works = works[: args.max_results]
        if not works:
            print("No fics found at that URL.", file=sys.stderr)
            sys.exit(1)
        if args.extract:
            # TSV out so callers can pipe through `cut`, `column -t`,
            # etc. Headerless on purpose — easier to feed back into
            # `--batch -`. Use \t as the separator, replace any
            # embedded tabs with a single space defensively.
            print(f"# {len(works)} works at {label}", file=sys.stderr)
            for w in works:
                row = "\t".join(
                    str(w.get(k, "")).replace("\t", " ")
                    for k in ("url", "title", "author", "words")
                )
                print(row)
            sys.exit(0)
        # --bulk: feed the URLs into the regular download path.
        urls = [w["url"] for w in works if w.get("url")]
        if not urls:
            print("Extracted works carried no URLs.", file=sys.stderr)
            sys.exit(1)
        print(f"List: {label}")
        print(f"Found {len(urls)} fics — starting batch download.")

    # --- --author: fetch the author's own stories, then batch-download ---
    elif args.author:
        if args.batch:
            parser.error("--author and --batch cannot be used together")
        try:
            author_name, story_urls = _scrape_author_stories(args.author, args)
        except NotImplementedError as exc:
            print(f"Author-page listings aren't supported for this site: {exc}",
                  file=sys.stderr)
            sys.exit(1)
        except (RateLimitError, CloudflareBlockError, StoryNotFoundError) as exc:
            print(f"Error fetching author page: {exc}", file=sys.stderr)
            sys.exit(1)
        if not story_urls:
            print("No stories found on the author page.", file=sys.stderr)
            sys.exit(1)
        print(f"Author: {author_name}")
        print(f"Found {len(story_urls)} stories.")
        urls = story_urls

    else:
        try:
            urls = _collect_urls(args)
        except FileNotFoundError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)

        # --subscribestar-story: a creator URL + a story title collapses
        # that creator's matching "Pt.N" posts into one merged work,
        # before author-URL expansion would fan the creator out to every
        # post.
        if getattr(args, "subscribestar_story", None):
            if args.format is None:
                args.format = "epub"
            if args.output is None:
                args.output = "."
            output_dir = Path(args.output)
            output_dir.mkdir(parents=True, exist_ok=True)
            sys.exit(0 if _handle_subscribestar_story(urls, args, output_dir) else 1)

        # --merge-series: peel off series URLs and render each as one file.
        if args.merge_series:
            series_urls = [u for u in urls if _is_series_url(u)]
            if series_urls:
                if args.format is None:
                    args.format = "epub"
                if args.output is None:
                    args.output = "."
                output_dir = Path(args.output)
                output_dir.mkdir(parents=True, exist_ok=True)
                ok = _handle_merge_series(series_urls, args, output_dir)
                urls = [u for u in urls if not _is_series_url(u)]
                if not urls:
                    sys.exit(0 if ok else 1)

        urls = _expand_author_and_series_urls(urls, args)

        if not urls:
            parser.error(
                "either a URL, --batch FILE, --update FILE, or "
                "--author URL is required"
            )

    if args.format is None:
        args.format = "epub"

    # Fail fast on a missing export dependency (e.g. ebooklib for epub,
    # edge-tts for audio) before any fetching, so a multi-URL batch /
    # --author run doesn't download every story and then fail per-story
    # at export time. Mirrors the pre-flight in the bulk-update handlers.
    try:
        check_format_deps(args.format)
    except ImportError as exc:
        print(f"Missing dependency: {exc}", file=sys.stderr)
        sys.exit(1)

    # --send-to-abs only makes sense for audiobook output, and a
    # misconfigured server should fail now — not after hours of TTS.
    if getattr(args, "send_to_abs", False):
        if args.format != "audio":
            parser.error("--send-to-abs requires -f audio (it uploads the M4B).")
        try:
            from .audiobookshelf import _config
            from .prefs import Prefs
            _config(Prefs())
        except Exception as exc:
            print(f"Audiobookshelf not configured: {exc}", file=sys.stderr)
            sys.exit(1)

    # Library auto-sort: if --output wasn't given and a library path is
    # configured, route fresh downloads into the library and let
    # _download_one derive the per-story subdir from metadata. Explicit
    # --output always wins so power users keep their one-off overrides.
    _apply_library_autosort(args)
    if args.output is None:
        args.output = "."
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    sys.exit(_run_batch(urls, args, output_dir))
