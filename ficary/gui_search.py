"""The Search tab and the five sites' search forms.

Split out of ``gui.py`` to keep the search surface (the five site
specs, ``SearchPanel`` and ``SearchArea``) together and independent
of the main frame's download pipeline. The search was a window per
site until 2.20.38, one window after, and a tab of the main window
since 2026-12-01. The panels
call back into ``MainFrame`` by attribute — the ``main_frame`` handle
they're constructed with — rather than importing the class, so this
module sits below ``gui.py`` in the dependency graph.

The ``_<site>_search_spec`` factories defer their ``.search``
imports to call time so opening the Search menu doesn't pay the
filter-constant import cost on launch for users who never search.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass

import wx
from wx.lib import scrolledpanel

from .gui_dialogs import MultiPickerDialog, SeriesPartsDialog
from .gui_ffn_browse import FFNBrowseMixin, saved_section
from .gui_help import set_help
from .gui_royalroad_form import (
    RoyalRoadFormMixin, entries_the_picker_cannot_show,
    saved_state_as_this_version_reads_it,
)


@dataclass(frozen=True)
class _SearchJob:
    """Immutable snapshot of a single search/load-more request.

    Built on the main thread before spawning the worker so the worker
    never reads frame-mutable state (``_exhausted_sites``, last query
    fields). The ``generation`` token lets the completion callback
    drop results from an earlier search that resolved after a newer
    one started — without it, an old slow page could overwrite a new
    fast page's results.
    """

    generation: int
    query: str
    filters: dict
    page: int
    append: bool
    exhausted_sites: frozenset

logger = logging.getLogger(__name__)


_SEARCH_COLUMNS = [
    ("Title", 240),
    ("Site", 100),
    ("Author", 120),
    ("Fandom", 140),
    ("Words", 70),
    ("Ch", 40),
    ("Rating", 80),
    ("Status", 90),
    # The day the story last changed, as YYYY-MM-DD. Blank for the
    # few sites whose listings give no date.
    ("Updated", 90),
]
# Column ordering: Site sits second so it's visible even in narrow
# windows and the reader can group results by archive at a glance.
# For per-site search frames (FFN, AO3, etc.) the Site cell stays
# blank since every row comes from the same archive.


def _ffn_search_spec():
    """FFN search supports story searches plus category and community browsing:

    * **Keyword search** — type a query, optionally narrow with the
      choice filters (Rating / Language / Status / Genre / Words /
      Crossover / Match in / Sort by).
    * **Fandom browse** — pick a fandom from the curated multi-picker
      or type one freely into the Fandom text field; results come
      from the category page directly. Parallel to the erotica tag
      surface. The Category dropdown pins which FFN section the slug
      resolves against (book / anime / movie / tv / etc.); leaving it
      on ``any`` triggers auto-detect across the popular categories
      in order.
    * **Directories** — browse complete category/fandom lists or find
      communities, then open their stories with native sorting and filters.
    """
    from .search import (
        FFN_CATEGORIES, FFN_CROSSOVER, FFN_GENRE, FFN_LANGUAGE,
        FFN_MATCH, FFN_RATING, FFN_SORT, FFN_STATUS, FFN_TIME,
        FFN_TOP_FANDOMS, FFN_WORDS,
    )
    from .ffn_browse import search_catalog
    # Annotate each curated fandom with its category so users scanning
    # the picker can tell ``Naruto [anime]`` from any same-name book.
    annotated_fandoms = [
        f"{label} [{cat}]" for label, cat, _ in FFN_TOP_FANDOMS
    ]
    return {
        "label": "Search FFN",
        "search_fn": search_catalog,
        "filters": [
            ("&Rating:", "rating", list(FFN_RATING)),
            ("&Language:", "language", list(FFN_LANGUAGE)),
            ("S&tatus:", "status", list(FFN_STATUS)),
            ("&Genre:", "genre", list(FFN_GENRE)),
            ("Genre &2:", "genre2", list(FFN_GENRE)),
            ("E&xclude genre:", "exclude_genre", list(FFN_GENRE)),
            ("&Words:", "min_words", list(FFN_WORDS)),
            ("T&ime:", "time", list(FFN_TIME)),
            ("&Crossover:", "crossover", list(FFN_CROSSOVER)),
            ("&Match in:", "match", list(FFN_MATCH)),
            ("Sor&t by:", "sort", list(FFN_SORT)),
            ("Cate&gory:", "category", list(FFN_CATEGORIES)),
        ],
        # Character / world filters apply only in fandom-browse mode (the
        # ids are fandom-specific). Free-text names — resolved against the
        # chosen fandom at search time — mirror AO3's character field, so
        # no dynamic per-fandom dropdown is needed.
        "text_filters": [
            ("Community &URL:", "community"),
            ("C&haracters (up to 4, comma-sep):", "characters"),
            ("World/&verse:", "world"),
            ("E&xclude characters (up to 2):", "exclude_characters"),
            ("Exclude wor&ld:", "exclude_world"),
        ],
        "checkboxes": [
            ("&Pairing (selected characters paired)", "pairing"),
        ],
        # Fandom-browse multi-picker. Mirrors the erotica tag picker
        # pattern: the same text control accepts free-typed input OR a
        # picker selection. Multi-select is exposed so the picker can
        # show every curated fandom, but ``search_ffn`` only uses the
        # FIRST entry — FFN fandom-browse is single-fandom by URL
        # shape.
        "multi_pickers": [
            ("&Fandom:", "fandom", "Pick FFN fandom", annotated_fandoms),
        ],
    }


def _ao3_search_spec():
    from .search import (
        AO3_CATEGORY, AO3_COMPLETE, AO3_CROSSOVER, AO3_LANGUAGES,
        AO3_RATING, AO3_SORT, AO3_WARNINGS, search_ao3,
    )
    return {
        "label": "Search AO3",
        "search_fn": search_ao3,
        "filters": [
            ("&Rating:", "rating", list(AO3_RATING)),
            ("Warn&ing:", "warning", list(AO3_WARNINGS)),
            ("Cate&gory:", "category", list(AO3_CATEGORY)),
            ("S&tatus:", "complete", list(AO3_COMPLETE)),
            ("&Crossover:", "crossover", list(AO3_CROSSOVER)),
            ("Lan&guage:", "language", list(AO3_LANGUAGES)),
            ("Sor&t by:", "sort", list(AO3_SORT)),
        ],
        "text_filters": [
            ("&Fandom:", "fandom"),
            ("&Character:", "character"),
            ("&Relationship:", "relationship"),
            ("Free&form tag:", "freeform"),
            ("Titl&e:", "title"),
            ("&Author:", "creator"),
            ("&Word count:", "word_count"),
        ],
        "checkboxes": [
            # Not Alt+S: the Search menu's (see SEARCH_BUTTON_LABEL).
            ("Si&ngle-chapter only", "single_chapter"),
        ],
    }


def _royalroad_search_spec():
    """Royal Road's form. Its Browse and Genre boxes are not here: ``RoyalRoadFormMixin`` builds those two, because the Browse box switches the rest of these on and off.

    Every letter is different from every other on the form, the Search, Results and Summary letters included, so each one goes where it says. Type and Sort by used to share Status's T, Min rating had Results' R, and every Pick button had K, which on Windows only moves between the controls that share a letter and presses none of them. Tags has no letter, there being none left in the word: its Pick tags button has K."""
    from .search import (
        RR_ORDER_BY, RR_STATUS, RR_TAGS, RR_TYPE, RR_WARNINGS,
        search_royalroad,
    )
    return {
        "label": "Search Royal Road",
        "search_fn": search_royalroad,
        # Royal Road sends twenty stories to a page, so twenty is what a search asks for: one request. Asking for the usual twenty-five fetched a second page for the other five, and every request is one more chance of a Cloudflare challenge.
        "page_size": 20,
        "filters": [
            ("S&tatus:", "status", list(RR_STATUS)),
            ("T&ype:", "type", list(RR_TYPE)),
            ("S&ort by:", "order_by", list(RR_ORDER_BY)),
        ],
        "text_filters": [
            ("Min &words:", "min_words"),
            ("Ma&x words:", "max_words"),
            ("Min rat&ing:", "min_rating"),
        ],
        # All three on one row: two to a row left Min rating on a row of its own.
        "text_filters_to_a_row": 3,
        "multi_pickers": [
            ("Tags:", "tags_picked", "Pick Royal Road tags", list(RR_TAGS)),
            (
                "War&nings:", "warnings",
                "Pick content warnings to require", list(RR_WARNINGS),
            ),
        ],
        # Each picker's button says what it picks, and has a letter of its own.
        "picker_buttons": {
            "tags_picked": "Pic&k tags...",
            "warnings": "Pi&ck warnings...",
        },
    }


def _wattpad_search_spec():
    from .search import WP_COMPLETED, WP_MATURE, search_wattpad
    return {
        "label": "Search Wattpad",
        "search_fn": search_wattpad,
        "filters": [
            ("&Mature:", "mature", list(WP_MATURE)),
            ("S&tatus:", "completed", list(WP_COMPLETED)),
        ],
    }


def _erotica_search_spec():
    """Unified "Erotic Story Search" — fans out across all 12
    erotica sites at once. Tag search is the primary input (multi-
    picker dialog) and sits immediately after the query box, per
    feedback that buried tag UX (as in the old Literotica-only
    search) makes this surface unusable.

    Tag options are annotated with their per-tag site-coverage count
    (e.g. "femdom [5 sites]") so users can tell well-covered kinks
    from niche ones before running a search that returns empty.

    The Site dropdown shows friendly labels (e.g.
    ``Adult-FanFiction.org (aff)``) instead of bare slugs — the slug
    is appended in parentheses so the existing ``_normalise_sites``
    contract still receives a slug-prefixed string it can parse
    without a separate label-to-slug map.
    """
    from .erotica.search import (
        EROTICA_SITE_LABELS,
        EROTICA_SITE_SLUGS,
        EROTICA_SORT,
        EROTICA_TAG_VOCABULARY,
        search_erotica,
        tag_site_count,
    )

    annotated_tags = [
        f"{tag} [{tag_site_count(tag)} sites]"
        for tag in EROTICA_TAG_VOCABULARY
    ]

    def _site_choice(slug: str) -> str:
        if slug == "all":
            return "All erotica sites"
        label = EROTICA_SITE_LABELS.get(slug, slug)
        return f"{label} ({slug})"

    site_choices = [_site_choice(s) for s in EROTICA_SITE_SLUGS]

    # ``min_words`` intentionally omitted from the GUI: most erotica
    # sites don't expose word counts on their listing pages, so the
    # filter was close to a no-op in practice — dropping it keeps the
    # form honest. The fan-out still accepts the kwarg if a scripted
    # caller wants to supply one.
    return {
        "label": "Erotic Story Search",
        "search_fn": search_erotica,
        "filters": [
            ("&Site:", "sites_choice", site_choices),
            # First entry (the site-grouped default) is index 0, which
            # ``_collect_filters`` treats as "no filter" — only
            # "Newest first" ever reaches ``search_erotica``. Dates
            # come from forum-backed sites (The Mousepad); undated
            # archive rows sort after the dated block.
            ("Sort &by:", "sort", list(EROTICA_SORT)),
        ],
        # Tags are the primary input — first multi-picker so the
        # tab order lands users on tags directly after the query box.
        "multi_pickers": [
            (
                "Ta&gs:", "tags", "Pick erotica tags",
                annotated_tags,
            ),
        ],
        "text_filters": [
            ("&Category (Lush/Nifty):", "category"),
            ("&Fandom (AFF):", "fandom"),
        ],
    }


# The results list's own least width, in pixels at 100% scaling. Its
# columns add up to about 970 pixels: asked for whole, they set the width
# of every site's form, and once a short window gave the form a scroll
# bar, a 1024-pixel screen cut off the form's right-hand edge
# (2026-12-01). The list scrolls across its own columns when it must, and
# the window is widened for all of them where the screen allows
# (``SearchPanel.width_wanted``).
RESULTS_NARROWEST = 400

# The Search button's two labels: it stops the search its own site is running.
# No button or check box on a tab uses a menu bar letter (F, E, S, L, R,
# W, V, H): on Windows the tab's letter beats the menu's, so Alt+E pressed
# Search instead of opening the Edit menu once the search form became a
# tab of the main window (proven on the Windows runner, 2026-12-01).
# Labels keep theirs: they only move the cursor, as they always did.
# tests/test_alt_letters.py holds every tab to it.
SEARCH_BUTTON_LABEL = "Se&arch"
STOP_SEARCH_BUTTON_LABEL = "Stop Se&arch"

# Said when a search is asked for while the app is busy, which used to do nothing at all.
SEARCH_WAITS_MESSAGE = (
    "Can't search yet: a download or another search is running. "
    "Try again when it has finished."
)


class SearchPanel(FFNBrowseMixin, RoyalRoadFormMixin, scrolledpanel.ScrolledPanel):
    """One site's search form and its results.

    The Search tab shows one site at a time (``SearchArea``): Ctrl+1 to Ctrl+5 or its Search in box choose which. Each site's panel is made the first time it is shown and kept after that, so its filters, its results and a search it is running are all still there when it is shown again. Its filters are saved for next time when the window closes.

    "Download Selected" / "Show Parts" push work back into the main
    frame's download pipeline, which owns the format, output folder,
    and audio settings.
    """

    _SITE_LABELS = {
        "ffn": "FFN",
        "ao3": "AO3",
        "royalroad": "Royal Road",
        "wattpad": "Wattpad",
        "erotica": "Erotic Story Search",
    }

    _PREF_KEY_BY_SITE = {
        "ffn": "search_state_ffn",
        "ao3": "search_state_ao3",
        "royalroad": "search_state_royalroad",
        "wattpad": "search_state_wattpad",
        "erotica": "search_state_erotica",
    }

    def __init__(self, parent, main_frame, site_key, spec):
        # It scrolls when the window is shorter than the site's form: in
        # the main window the tab shares the height with the status pane,
        # and on a 768-pixel screen FFN's results list was squeezed to
        # nothing (seen on the Windows runner, 2026-12-01). Laid out at
        # its full height instead, the list gets the ten lines it asks
        # for, and the control with the cursor is scrolled into view.
        super().__init__(parent, style=wx.TAB_TRAVERSAL | wx.VSCROLL)
        self.main_frame = main_frame
        self.site_key = site_key
        self.spec = spec
        self.search_fn = spec["search_fn"]
        self.filter_ctrls = {}
        self.text_ctrls = {}
        self.checkbox_ctrls = {}
        # The label in front of each box, and the Pick button after a
        # box that has one, by the box's key: a site whose form switches
        # boxes off (Royal Road's lists) switches these off with them.
        self.label_ctrls = {}
        self.picker_buttons = {}
        # Multi-picker option lists, keyed by field. Held mutably so the
        # erotica frame can re-scope the tag picker to the selected site
        # (see ``_on_erotica_site_change``); the picker button reads the
        # current list at click time rather than a value captured at
        # build. ``_erotica_tags_master`` is the unfiltered annotated
        # tag list to filter back from when the site widens to "all".
        self.multi_options = {}
        self._erotica_tags_master = None
        self.results = []
        self._raw_results = []
        self.next_page = 1
        self.last_query = None
        # Erotica fan-out state: which sites have already yielded their
        # full tail so Load More skips them instead of polling for the
        # same rows over and over. Empty for every per-site frame.
        self._exhausted_sites: set = set()
        # Canonical "every site this search was eligible to query"
        # snapshot, set on the initial search and preserved across Load
        # More. Used as the denominator for the all-exhausted check —
        # ``len(self._exhausted_sites) >= len(new_site_stats)`` is wrong
        # because Load More's ``site_stats`` only includes still-active
        # sites (skip_sites pruned the exhausted ones away).
        self._initial_eligible_sites: set = set()
        self.last_filters = {}
        # True once fetch_until_limit (per-site) or the erotica fan-out
        # signals it has no more upstream pages — drives Load More
        # enable/disable so an empty filtered page (e.g. all-Mature
        # Wattpad result page with ``mature=exclude``) doesn't mistake
        # itself for end-of-results.
        self._upstream_exhausted = False
        # Generation token: bumped every time a new search/load-more
        # is started. The worker's completion callback ignores results
        # whose generation no longer matches, so a slow first request
        # can't overwrite the results of a faster second request.
        self._search_generation = 0
        # Token identifying this panel's claim on the main frame's
        # global busy flag while its search runs. None when it has no
        # search running; the Search button reads it to know whether it
        # is a Stop Search button.
        self._busy_token = None
        # Whether the search running is a Load More, which keeps the
        # results already shown if it is stopped.
        self._running_load_more = False
        # The SearchArea holding every site, set by it, so a search that
        # has to wait can say which other site's search it waits for.
        self.area = None
        # Set False when the window closes so worker-thread CallAfter
        # callbacks (search results, error MessageBoxes) become no-ops
        # on a destroyed panel. An erotica fan-out can take 30+ seconds;
        # if the user closes mid-search the late callbacks would
        # otherwise touch destroyed wx widgets.
        self._alive = True

        if self.site_key == "ffn":
            self._init_ffn_browse()
        self._build_ui()
        self.SetupScrolling(scroll_x=False, scroll_y=True, scrollToTop=False)
        self._load_state()
        # Made while a batch or another search holds the app, it starts
        # out busy, as the sites made before it are. Only that counts:
        # an ordinary download running doesn't, and nothing would turn
        # the buttons back on when it ended (searching then says why it
        # has to wait).
        self.apply_busy(bool(self.main_frame._global_busy))

    def _build_ui(self):
        panel = self
        sizer = wx.BoxSizer(wx.VERTICAL)
        pad = 6
        self._results_padding = pad

        if self.site_key == "ffn":
            self._build_ffn_navigation(panel, sizer, pad)

        # Query row
        q_row = wx.BoxSizer(wx.HORIZONTAL)
        self.query_label = wx.StaticText(panel, label="&Query:")
        q_row.Add(
            self.query_label,
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4,
        )
        self.query_ctrl = wx.TextCtrl(panel, style=wx.TE_PROCESS_ENTER)
        self.query_ctrl.SetName(f"{self.spec['label']} query")
        self.query_ctrl.Bind(wx.EVT_TEXT_ENTER, lambda e: self._on_search())
        q_row.Add(self.query_ctrl, 1, wx.RIGHT, 4)

        self.search_btn = wx.Button(panel, label=SEARCH_BUTTON_LABEL)
        self.search_btn.Bind(wx.EVT_BUTTON, lambda e: self._on_search_button())
        q_row.Add(self.search_btn, 0)
        sizer.Add(q_row, 0, wx.EXPAND | wx.ALL, pad)

        if self.site_key == "royalroad":
            self._build_rr_browse_row(panel, sizer, pad)

        # Choice filters
        if self.spec.get("filters"):
            fgrid = wx.FlexGridSizer(rows=0, cols=8, hgap=4, vgap=4)
            for label, key, choices in self.spec["filters"]:
                self.label_ctrls[key] = wx.StaticText(panel, label=label)
                fgrid.Add(
                    self.label_ctrls[key],
                    0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4,
                )
                ctrl = wx.Choice(panel, choices=choices)
                ctrl.SetSelection(0)
                ctrl.SetName(label.replace("&", "").rstrip(":"))
                fgrid.Add(ctrl, 0, wx.RIGHT, 12)
                self.filter_ctrls[key] = ctrl
            sizer.Add(fgrid, 0, wx.EXPAND | wx.ALL, pad)

        # Free-text filters
        if self.spec.get("text_filters"):
            # Two boxes to a row, each with its label, unless the site asks for another number.
            boxes_to_a_row = self.spec.get("text_filters_to_a_row", 2)
            tgrid = wx.FlexGridSizer(rows=0, cols=2 * boxes_to_a_row, hgap=4, vgap=4)
            for label, key in self.spec["text_filters"]:
                self.label_ctrls[key] = wx.StaticText(panel, label=label)
                tgrid.Add(
                    self.label_ctrls[key],
                    0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4,
                )
                ctrl = wx.TextCtrl(panel, size=(140, -1))
                ctrl.SetName(label.replace("&", "").rstrip(":"))
                tgrid.Add(ctrl, 0, wx.RIGHT, 12)
                self.text_ctrls[key] = ctrl
            sizer.Add(tgrid, 0, wx.EXPAND | wx.ALL, pad)

        # Multi-pickers (checkable-list dialogs for tags/genres/warnings)
        if self.spec.get("multi_pickers"):
            picker_button_labels = self.spec.get("picker_buttons", {})
            for mp_label, mp_key, mp_title, mp_options in self.spec["multi_pickers"]:
                row = wx.BoxSizer(wx.HORIZONTAL)
                self.label_ctrls[mp_key] = wx.StaticText(panel, label=mp_label)
                row.Add(
                    self.label_ctrls[mp_key],
                    0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4,
                )
                ctrl = wx.TextCtrl(panel, size=(320, -1))
                ctrl.SetName(mp_label.replace("&", "").rstrip(":"))
                row.Add(ctrl, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
                self.multi_options[mp_key] = list(mp_options)
                btn = wx.Button(panel, label=picker_button_labels.get(mp_key, "Pic&k..."))
                self.picker_buttons[mp_key] = btn
                if self.site_key == "ffn" and mp_key == "fandom":
                    self._ffn_fandom_picker = btn
                btn.Bind(
                    wx.EVT_BUTTON,
                    lambda evt, c=ctrl, t=mp_title, k=mp_key:
                        self._open_multi_picker(c, t, self.multi_options[k]),
                )
                row.Add(btn, 0)
                sizer.Add(row, 0, wx.EXPAND | wx.ALL, pad)
                self.text_ctrls[mp_key] = ctrl
                if self.site_key == "erotica" and mp_key == "tags":
                    self._erotica_tags_master = list(mp_options)

        # Erotica: re-scope the tag picker to whichever site is selected
        # so users only see (and keep) tags that site actually searches.
        # A status line carries the change to screen readers, which
        # otherwise can't tell the picker's contents shifted.
        if self.site_key == "erotica" and "sites_choice" in self.filter_ctrls:
            self.erotica_tag_status = wx.StaticText(panel, label="")
            self.erotica_tag_status.SetName("Tag filter status")
            sizer.Add(self.erotica_tag_status, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, pad)
            self.filter_ctrls["sites_choice"].Bind(
                wx.EVT_CHOICE, self._on_erotica_site_change,
            )

        # Checkboxes. ``SetName`` is required for NVDA to read the
        # widget reliably — wx exposes the visible ``label=`` as the
        # accessible name on Linux/Mac but on Windows, the search
        # frame's child-of-frame layout reads as unlabeled without an
        # explicit name. Matches the pattern used for the Choice /
        # TextCtrl filters above.
        if self.spec.get("checkboxes"):
            cb_row = wx.BoxSizer(wx.HORIZONTAL)
            for label, key in self.spec["checkboxes"]:
                ctrl = wx.CheckBox(panel, label=label)
                ctrl.SetName(label.replace("&", ""))
                cb_row.Add(ctrl, 0, wx.RIGHT, 16)
                self.checkbox_ctrls[key] = ctrl
            sizer.Add(cb_row, 0, wx.EXPAND | wx.ALL, pad)

        # Results list
        sizer.Add(
            wx.StaticText(panel, label="&Results:"),
            0, wx.LEFT | wx.TOP, pad,
        )
        # Multi-select + native checkboxes. ``EnableCheckBoxes(True)``
        # gives every row a real MSAA-reported tick that NVDA reads
        # natively — no leading "[x] " text mirror, since duplicating
        # the state in the title made the screen reader announce
        # "checked, x, Title" on every row. Space toggles the
        # focused row.
        self.results_ctrl = wx.ListCtrl(
            panel,
            style=wx.LC_REPORT | wx.BORDER_SUNKEN,
        )
        self.results_ctrl.SetName(f"{self.spec['label']} results")
        self.results_ctrl.SetMinSize((self.FromDIP(RESULTS_NARROWEST), -1))
        self.results_ctrl.EnableCheckBoxes(True)
        for i, (col_label, width) in enumerate(_SEARCH_COLUMNS):
            self.results_ctrl.InsertColumn(i, col_label, width=width)
        self.results_ctrl.Bind(
            wx.EVT_LIST_ITEM_SELECTED, self._on_result_select,
        )
        self.results_ctrl.Bind(
            wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self._on_result_activated(),
        )
        self.results_ctrl.Bind(
            wx.EVT_LIST_ITEM_CHECKED, self._on_result_checked,
        )
        self.results_ctrl.Bind(
            wx.EVT_LIST_ITEM_UNCHECKED, self._on_result_checked,
        )
        self.results_ctrl.Bind(wx.EVT_CHAR_HOOK, self._on_results_char_hook)
        sizer.Add(self.results_ctrl, 1, wx.EXPAND | wx.ALL, pad)

        # Summary
        sizer.Add(
            wx.StaticText(panel, label="S&ummary:"),
            0, wx.LEFT | wx.TOP, pad,
        )
        self.summary_ctrl = wx.TextCtrl(
            panel,
            style=wx.TE_MULTILINE | wx.TE_READONLY,
            size=(-1, 70),
        )
        self.summary_ctrl.SetName(f"{self.spec['label']} summary")
        sizer.Add(self.summary_ctrl, 0, wx.EXPAND | wx.ALL, pad)

        dl_row = wx.BoxSizer(wx.HORIZONTAL)
        # Not Alt+W, the Watchlist menu's (see SEARCH_BUTTON_LABEL).
        self.search_dl_btn = wx.Button(panel, label="&Download Selected")
        self.search_dl_btn.Bind(
            wx.EVT_BUTTON, lambda e: self._on_search_download(),
        )
        self.search_dl_btn.Disable()
        dl_row.Add(self.search_dl_btn, 0, wx.RIGHT, 8)

        self.show_parts_btn = wx.Button(panel, label="Show &Parts...")
        self.show_parts_btn.Bind(
            wx.EVT_BUTTON, lambda e: self._on_show_parts(),
        )
        self.show_parts_btn.Disable()
        dl_row.Add(self.show_parts_btn, 0, wx.RIGHT, 8)

        # Pick-Multiple opens the same author-page-style checklist
        # dialog used for author-URL downloads — works, tick what you
        # want, bulk download. Only meaningful for the unified erotica
        # frame because it's the one that tends to return a large
        # batch from many sources at once; per-site frames keep their
        # single-row Download Selected flow unchanged.
        self.pick_multi_btn = wx.Button(panel, label="&Pick Multiple...")
        self.pick_multi_btn.Bind(
            wx.EVT_BUTTON, lambda e: self._on_pick_multiple(),
        )
        self.pick_multi_btn.Disable()
        if self.site_key != "erotica":
            self.pick_multi_btn.Hide()
        dl_row.Add(self.pick_multi_btn, 0, wx.RIGHT, 8)

        # The Mousepad publishes its stories as forum threads grouped
        # into sections, which a keyword search can't show you — you
        # have to be able to look at what is there. It belongs in this
        # window rather than the Search menu because these are erotic
        # stories and this is where they are looked for.
        self.browse_forum_btn = wx.Button(
            panel, label="&Browse The Mousepad...",
        )
        self.browse_forum_btn.SetName("Browse The Mousepad story sections")
        self.browse_forum_btn.Bind(
            wx.EVT_BUTTON, lambda e: self._on_browse_forum(),
        )
        if self.site_key != "erotica":
            self.browse_forum_btn.Hide()
        dl_row.Add(self.browse_forum_btn, 0, wx.RIGHT, 8)

        self.load_more_btn = wx.Button(panel, label="Load &More")
        self.load_more_btn.Bind(
            wx.EVT_BUTTON, lambda e: self._on_load_more(),
        )
        self.load_more_btn.Disable()
        # Load More IS visible for the erotica frame as of round-7:
        # the initial fan-out already drives several pages internally
        # via fetch_erotica_until_limit, but a broad tag like ``feet``
        # or ``femdom`` across 5+ sites can easily have more than the
        # initial 25-row batch. Without the button users had no escape
        # hatch when they wanted to see beyond what the first fan-out
        # surfaced. The button stays disabled until the fan-out reports
        # at least one still-non-exhausted site in the eligible cohort.
        dl_row.Add(self.load_more_btn, 0)
        sizer.Add(dl_row, 0, wx.ALL, pad)

        panel.SetSizer(sizer)
        if self.site_key == "ffn":
            self._bind_ffn_navigation()

    # ── Delegates ─────────────────────────────────────────────

    def _log(self, msg):
        self.main_frame._log(msg)

    # ── State persistence ─────────────────────────────────────

    def _load_state(self):
        raw = self.main_frame.prefs.get(self._PREF_KEY_BY_SITE[self.site_key])
        if not raw:
            return
        try:
            state = json.loads(raw)
        except (TypeError, ValueError):
            return
        if not isinstance(state, dict):
            return
        if self.site_key == "royalroad":
            try:
                state = saved_state_as_this_version_reads_it(state)
            except Exception:
                # This runs while the form is built, so whatever is
                # raised here leaves Royal Road's search unable to open
                # until the settings are cleared by hand. Settings that
                # cannot be brought up to date are left out whole, as
                # settings that are no JSON are. The traceback goes to
                # the log file alone: at Warning it would be printed in
                # the status pane, every line of it.
                logger.warning(
                    "Royal Road's saved search settings could not be read, "
                    "so its search form has opened without them."
                )
                logger.debug(
                    "What stopped Royal Road's saved search settings being read",
                    exc_info=True,
                )
                return
        # Ignore any legacy "query" a previous version wrote — query is
        # intentionally not persisted.
        for key, value in saved_section(state, "filters").items():
            # A sort belongs to the query it was chosen for. Restoring
            # Royal Road's non-relevance sort into a fresh title search can
            # push the exact match hundreds of fuzzy rows down (for example,
            # an older stub under "Last update"). The user can still choose
            # another sort for the current dialog; only stale restoration is
            # suppressed.
            if self.site_key == "royalroad" and key == "order_by":
                continue
            ctrl = self.filter_ctrls.get(key)
            if ctrl and isinstance(value, str) and value:
                ctrl.SetStringSelection(value)
        for key, value in saved_section(state, "text").items():
            ctrl = self.text_ctrls.get(key)
            if ctrl and isinstance(value, str):
                ctrl.SetValue(value)
        for key, value in saved_section(state, "checks").items():
            ctrl = self.checkbox_ctrls.get(key)
            if ctrl is not None:
                ctrl.SetValue(bool(value))
        if self.site_key == "ffn":
            self._load_ffn_state(state)
        if self.site_key == "royalroad":
            # A list saved in the Browse box switches the other boxes off again.
            self._refresh_rr_controls()

    def save_state(self):
        state = {
            "filters": {
                key: ctrl.GetStringSelection()
                for key, ctrl in self.filter_ctrls.items()
            },
            "text": {
                key: ctrl.GetValue()
                for key, ctrl in self.text_ctrls.items()
            },
            "checks": {
                key: bool(ctrl.GetValue())
                for key, ctrl in self.checkbox_ctrls.items()
            },
        }
        if self.site_key == "ffn":
            self._ffn_state(state)
        self.main_frame.prefs.set(
            self._PREF_KEY_BY_SITE[self.site_key], json.dumps(state),
        )

    # ── Busy state, driven from MainFrame._set_busy ──────────

    def apply_busy(self, busy):
        # While this site's own search runs, the Search button stops it:
        # closing the window was the only way to give up on a search that
        # hung, and the window is shared by every site now.
        searching = self.searching
        label = STOP_SEARCH_BUTTON_LABEL if searching else SEARCH_BUTTON_LABEL
        if self.search_btn.GetLabel() != label:
            self.search_btn.SetLabel(label)
            self.Layout()
        self._set_enabled(self.search_btn, searching or not busy)
        has_ticked = bool(self._checked_rows())
        focused_idx = self.results_ctrl.GetFirstSelected()
        has_focus = focused_idx != -1
        focused_is_series = False
        if has_focus and 0 <= focused_idx < len(self.results):
            focused_is_series = bool(
                self.results[focused_idx].get("is_series")
            )
        # Download button fires on ticked rows first, else on the
        # focused row — either way needs something to act on.
        self._set_enabled(self.search_dl_btn, not busy and (has_ticked or has_focus))
        # Show Parts is only meaningful for a single series row; it
        # ignores ticks and works off the focused row.
        self._set_enabled(
            self.show_parts_btn, not busy and has_focus and focused_is_series,
        )
        # Load More needs (a) a prior search to anchor pagination, AND
        # (b) the upstream signalled it has more pages. Empty filtered
        # pages don't disable the button anymore — fetch_until_limit
        # walks through them and surfaces the upstream-exhausted bit.
        self._set_enabled(
            self.load_more_btn,
            not busy
            and self.last_query is not None
            and not self._upstream_exhausted,
        )
        # Pick-Multiple is enabled whenever we have at least one
        # result and aren't mid-download. The button is hidden on
        # per-site frames so we don't need a site-key check here.
        self._set_enabled(self.pick_multi_btn, not busy and bool(self.results))
        if self.site_key == "ffn":
            self._apply_ffn_busy(busy)

    def _set_enabled(self, ctrl, on: bool) -> None:
        """``ctrl.Enable(on)``, first moving the cursor off it if it has it and is being switched off.

        Windows moves the cursor off a control switched off as if Tab were pressed (wxWidgets does it, src/msw/window.cpp). From the last button in a site's form, Load More, that left the form for the Search in box, where an arrow key meant to read the new results changes the site. The cursor goes to the results list instead, where Load More's rows arrive, or the query box when there are none."""
        if not on and ctrl.IsEnabled() and wx.Window.FindFocus() is ctrl:
            if self.results_ctrl.GetItemCount():
                self.results_ctrl.SetFocus()
            else:
                self._first_box(about_to_be_switched_off=ctrl).SetFocus()
        ctrl.Enable(on)

    def _first_box(self, about_to_be_switched_off=None):
        """The box the cursor goes to when it is put on the form: the query box, or Royal Road's Browse box while a list has the query box switched off (or is about to: the box named is one that is still on but won't be). The cursor can't be put on a box that is switched off: it stays wherever it was, which may be a site out of sight."""
        query_box_is_off = about_to_be_switched_off is self.query_ctrl or not self.query_ctrl.IsThisEnabled()
        if self.site_key == "royalroad" and query_box_is_off:
            return self.filter_ctrls["list"]
        return self.query_ctrl

    # ── Multi-picker ──────────────────────────────────────────

    def _open_multi_picker(self, ctrl, title, options):
        current = [
            s.strip() for s in ctrl.GetValue().split(",") if s.strip()
        ]
        dlg = MultiPickerDialog(self, title, list(options), initial=current)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                picked = list(dlg.picked_labels())
                if self.site_key == "royalroad":
                    # What the box holds that the picker has no entry for stays in the box: a genre typed among the tags, or a tag Royal Road has added since. (Only here: the erotica form's entries carry a count that changes with the site chosen, and its own code prunes them.)
                    picked += entries_the_picker_cannot_show(current, list(options))
                ctrl.SetValue(", ".join(picked))
        finally:
            dlg.Destroy()

    @staticmethod
    def _tag_base(label: str) -> str:
        """Bare vocab tag from an annotated picker label (``"femdom
        [5 sites]"`` -> ``"femdom"``)."""
        return label.split(" [", 1)[0].strip()

    def _on_erotica_site_change(self, evt):
        """Re-scope the tag picker to the newly selected site: show only
        that site's searchable tags, drop any picked tags it can't
        search, and announce both to the screen reader."""
        evt.Skip()
        from .erotica.search import (
            EROTICA_SITE_LABELS, _extract_slug, tags_for_site,
        )
        from .gui import _announce_label
        if self._erotica_tags_master is None:
            return
        slug = _extract_slug(
            self.filter_ctrls["sites_choice"].GetStringSelection(),
        )
        allowed = set(tags_for_site(slug))
        self.multi_options["tags"] = [
            lbl for lbl in self._erotica_tags_master
            if self._tag_base(lbl) in allowed
        ]

        # Prune already-picked tags the new site can't search.
        tags_ctrl = self.text_ctrls["tags"]
        picked = [s.strip() for s in tags_ctrl.GetValue().split(",") if s.strip()]
        dropped = [p for p in picked if self._tag_base(p) not in allowed]
        if dropped:
            tags_ctrl.SetValue(
                ", ".join(p for p in picked if p not in dropped),
            )

        label = EROTICA_SITE_LABELS.get(slug, slug)
        n = len(self.multi_options["tags"])
        if n:
            msg = f"Tags: {n} available on {label}."
        else:
            msg = f"{label} has no tag categories; tag filter cleared."
        if dropped:
            bare = ", ".join(self._tag_base(d) for d in dropped)
            msg += f" Removed {len(dropped)} not on this site: {bare}."
        _announce_label(self.erotica_tag_status, msg)

    # ── Search ────────────────────────────────────────────────

    def _collect_filters(self):
        filters = {}
        # A box the form has switched off is left out. FFN's directories and Royal Road's lists switch boxes off.
        leaves_out_what_is_off = self.site_key in ("ffn", "royalroad")
        for key, ctrl in self.filter_ctrls.items():
            if leaves_out_what_is_off and not ctrl.IsEnabled():
                continue
            idx = ctrl.GetSelection()
            if idx <= 0:
                # First entry is always "any"/"all"/"best match" — no filter
                continue
            filters[key] = ctrl.GetString(idx)
        for key, ctrl in self.text_ctrls.items():
            if leaves_out_what_is_off and not ctrl.IsEnabled():
                continue
            value = ctrl.GetValue().strip()
            if value:
                filters[key] = value
        for key, ctrl in self.checkbox_ctrls.items():
            if (self.site_key != "ffn" or ctrl.IsEnabled()) and ctrl.GetValue():
                filters[key] = True
        if self.site_key == "ffn":
            return self._ffn_filters(filters)
        return filters

    def _on_search_button(self):
        """The Search button: stops this site's search when one is running, else searches."""
        if self.stop_search():
            return
        self._on_search()

    def _say_why_searching_waits(self) -> None:
        """Say why a search can't start yet, naming another site's search when that is what holds it up, and how to stop it."""
        others = self.area.panels() if self.area is not None else []
        running = next((panel for panel in others if panel is not self and panel.searching), None)
        if running is not None:
            message = (
                f"Can't search yet: the {running.site_label} search is still running. "
                "Its Stop Search button stops it."
            )
        else:
            message = SEARCH_WAITS_MESSAGE
        # The main window's log is in another window; this answers what
        # was just pressed, here: in the summary box, and spoken.
        self._log(message)
        self.summary_ctrl.SetValue(message)
        self._reply(message)

    def _on_search(self):
        query = self.query_ctrl.GetValue().strip()
        if self.main_frame._downloading:
            self._say_why_searching_waits()
            return
        filters = self._collect_filters()
        # Most searches need a free-text query, but several site/filter
        # combinations are valid without one:
        #   • RR list browse (Rising Stars, Best Rated, …)
        #   • RR filter-only browse (genre, tags, warnings, numeric bounds)
        #   • Literotica category browse — the category slug IS the target.
        list_browse = self.site_key == "royalroad" and bool(filters.get("list"))
        if list_browse:
            # A list can't be searched by title, and its query box is
            # switched off. What was typed there before the list was
            # chosen is no part of this search. (A title typed with a
            # list chosen used to put the Browse box back to the search
            # without a word.)
            query = ""
        rr_filter_only = (
            self.site_key == "royalroad"
            and any(
                filters.get(k)
                for k in (
                    "genre", "tags_picked", "warnings",
                    "status", "type", "order_by",
                    "min_words", "max_words", "min_rating",
                )
            )
        )
        # Erotica fan-out: tag-only (or site + category/fandom) browses
        # are valid without a query — the chosen kink IS the search
        # target. Every back-end site's search function treats an empty
        # query as "browse the tag/category" rather than "return
        # everything", so the fan-out still produces a useful batch.
        # Literotica category browse also goes through the fan-out now
        # that the standalone Literotica frame has been folded in.
        erotica_filter_only = (
            self.site_key == "erotica"
            and any(
                filters.get(k)
                for k in (
                    "tags", "tags_picked", "sites_choice",
                    "category", "fandom",
                )
            )
        )
        # AO3 supports filter-only browsing: a Fandom name + Complete +
        # English + Explicit is a perfectly valid empty-query search on
        # AO3's /works/search endpoint. The choice filters
        # (rating/category/complete/crossover/language/sort) and the
        # free-text filters (fandom/character/relationship/freeform/
        # word_count) all narrow the result set on their own.
        ao3_filter_only = (
            self.site_key == "ao3"
            and any(
                filters.get(k)
                for k in (
                    "rating", "category", "complete", "crossover",
                    "language", "sort", "single_chapter",
                    "fandom", "character", "relationship", "freeform",
                    "word_count", "title", "creator",
                )
            )
        )
        # FFN fandom-browse: ``/<category>/<slug>/`` listings are
        # valid without a free-text query — the fandom IS the search
        # target. Mirrors the erotica tag-only flow.
        ffn_filter_only = (
            self.site_key == "ffn"
            and (
                bool(filters.get("fandom") or filters.get("community"))
                or filters.get("browse") in ("categories", "communities")
            )
        )
        if not query and not (
            list_browse or rr_filter_only or erotica_filter_only
            or ao3_filter_only or ffn_filter_only
        ):
            self._say_there_is_nothing_to_search_for()
            return
        self._busy_token = object()
        self.main_frame._set_busy(
            True, kind="search", owner=self._busy_token,
        )
        self.results_ctrl.DeleteAllItems()
        self.summary_ctrl.SetValue("")
        self.results = []
        self._raw_results = []
        self.next_page = 1
        self._exhausted_sites = set()
        self._initial_eligible_sites = set()
        self._upstream_exhausted = False
        self.last_query = query
        self.last_filters = filters
        filter_str = (
            " [" + ", ".join(f"{k}={v}" for k, v in filters.items()) + "]"
            if filters else ""
        )
        site_label = self._SITE_LABELS.get(self.site_key, self.site_key)
        if list_browse:
            genre = filters.get("genre")
            narrowed = f", {genre} only" if genre else ""
            self._log(f"Loading Royal Road's {filters['list']} list{narrowed}.")
        else:
            self._log(f"Searching {site_label} for: {query}{filter_str}")
        self._spawn_search_worker(query, filters, page=1, append=False)

    # What a search with nothing to search for is told, by site: what would make it one.
    _NOTHING_TO_SEARCH_FOR = {
        "ffn": "Nothing to search for yet. Type something in the Query box, or name a fandom or a community.",
        "ao3": "Nothing to search for yet. Type something in the Query box, or fill in a filter.",
        "royalroad": (
            "Nothing to search for yet. Type a title in the Query box, choose a genre or another filter, "
            "or choose one of Royal Road's lists in the Browse box."
        ),
        "wattpad": "Nothing to search for yet. Type something in the Query box.",
        "erotica": "Nothing to search for yet. Type something in the Query box, or pick a tag, a site or a category.",
    }

    def _say_there_is_nothing_to_search_for(self) -> None:
        """Answer a search that has nothing to search for, here: in the summary box, and spoken. It used to be one line in the main window's status pane, "Error: Please enter a search query.", so on the form itself Search did nothing at all."""
        message = self._NOTHING_TO_SEARCH_FOR[self.site_key]
        self._log(message)
        self.summary_ctrl.SetValue(message)
        self._reply(message)

    def _on_load_more(self):
        if self.last_query is None:
            return
        if self.main_frame._downloading:
            self._say_why_searching_waits()
            return
        self._busy_token = object()
        self.main_frame._set_busy(
            True, kind="search", owner=self._busy_token,
        )
        self._log(f"Loading page {self.next_page}...")
        self._spawn_search_worker(
            self.last_query, self.last_filters,
            page=self.next_page, append=True,
        )

    def _spawn_search_worker(self, query, filters, *, page, append):
        """Snapshot main-thread state into a frozen _SearchJob and
        hand it to a daemon worker.

        Snapshotting ``_exhausted_sites`` here (instead of letting the
        worker read it) is the threading guarantee — the worker only
        ever sees an immutable frozenset.
        """
        self._search_generation += 1
        self._running_load_more = append
        job = _SearchJob(
            generation=self._search_generation,
            query=query,
            filters=dict(filters),
            page=page,
            append=append,
            exhausted_sites=frozenset(self._exhausted_sites),
        )
        threading.Thread(
            target=self._run_search, args=(job,), daemon=True,
        ).start()

    def _run_search(self, job: _SearchJob):
        """WORKER THREAD.

        Only reads its frozen ``_SearchJob`` and the thread-safe
        ``main_frame._log`` / ``_set_busy`` (both already marshal
        internally). Marshals a single completion callback so the busy
        flag and result population happen atomically on the main
        thread — splitting the two was the round-5 race we keep
        hitting.
        """
        from .search import fetch_erotica_until_limit, fetch_until_limit
        try:
            # Erotica fan-out goes through ``fetch_erotica_until_limit``
            # so the ``ErotiCAResults`` wrapper (carrying ``site_stats``
            # / ``exhausted_sites``) survives multi-page fetches. The
            # plain ``fetch_until_limit`` flattens to a list, which is
            # why the erotica path bypassed it before — but bypassing
            # also meant only one page got fetched per click, capping
            # broad tag searches at ``PER_SITE_LIMIT * supported_sites``
            # rows and surfacing as the "I searched feet and only got
            # ~20 results" report.
            if self.site_key == "erotica":
                page_results, next_page = fetch_erotica_until_limit(
                    self.search_fn, job.query,
                    limit=25, start_page=job.page,
                    skip_sites=set(job.exhausted_sites), **job.filters,
                )
            else:
                page_results, next_page = fetch_until_limit(
                    self.search_fn, job.query,
                    limit=self.spec.get("page_size", 25),
                    start_page=job.page, **job.filters,
                )
        except Exception as exc:
            import traceback
            tb = traceback.format_exc()
            if self._alive:
                wx.CallAfter(
                    self._on_search_finished, job, None, 0, str(exc), tb,
                )
            else:
                self._release_busy()
            return
        if self._alive:
            wx.CallAfter(
                self._on_search_finished,
                job, page_results, next_page, None, None,
            )
        else:
            # The window closed while this search was running. Nobody
            # will run the completion callback, so settle the busy flag
            # here or the whole app stays blocked until restart.
            self._release_busy()

    def _on_search_finished(self, job, page_results, next_page, error, tb):
        """Single main-thread completion callback for the search worker.

        - ``not self`` catches a parent-destroy teardown path that
          didn't run our _on_close (so ``_alive`` stayed True). Cheap
          defensive guard against the wx C++ peer already being gone.
        - The generation check drops a stale result if a newer search
          / load-more started before this completion ran.
        - Busy and results are updated atomically — busy used to be
          cleared in the worker thread BEFORE _populate_results
          dispatched, so a fast second click could squeeze in between
          and trigger a partial double-search.
        """
        if not self or not self._alive:
            self._release_busy()
            return
        if job.generation != self._search_generation:
            return
        try:
            if error is not None:
                self._log(f"Search error: {error}")
                if tb:
                    self._log(tb.rstrip())
                # ``_log`` writes to the status pane and nowhere else, so a search that failed on someone's machine left nothing in their log file. At Debug, which goes to the file only: at Info or above the status pane would show it a second time.
                logger.debug("The %s search failed: %s\n%s", self.site_label, error, (tb or "").rstrip())
                self._show_search_error(error)
                return
            self._populate_results(page_results, next_page, job.append)
        finally:
            self._release_busy()

    def _show_search_error(self, message: str) -> None:
        # ``not self`` catches the wx C++ peer being torn down via
        # parent-destroy. The check is cheap and avoids the rare
        # "wrapped C/C++ object has been deleted" crash if the search
        # error lands during an app-teardown that skipped _on_close.
        if not self or not self._alive:
            return
        if not self._in_use():
            # Someone who has gone on to another site, or another window,
            # isn't stopped by a box: the summary keeps the reason for when
            # they come back, and the screen reader says it now.
            self.summary_ctrl.SetValue(f"Search failed: {message}")
            self._announce(f"The {self.site_label} search failed: {message}")
            return
        wx.MessageBox(
            f"Search failed:\n\n{message}",
            "Search Error",
            wx.OK | wx.ICON_ERROR, self,
        )

    def _in_use(self) -> bool:
        """Whether this site's form is the one being used: showing, in the active window, with the cursor somewhere in it.

        A search that finishes moves the cursor to its results only then. The window holds every site, so moving it otherwise dropped the cursor into a site out of sight, where a screen reader says nothing and typing goes nowhere."""
        window = self.GetTopLevelParent()
        if window is None or not window.IsActive() or not self.IsShownOnScreen():
            return False
        focused = wx.Window.FindFocus()
        # Nowhere at all, in a window that is active, is a cursor this
        # window lost, and the results are the place to put it back.
        if focused is None:
            return True
        return focused is self or self.IsDescendant(focused)

    def _announce(self, text: str) -> None:
        """Have the screen reader say ``text``, as the main window does when a job finishes (if that setting is on)."""
        announce = getattr(self.main_frame, "_announce", None)
        if callable(announce):
            announce(text)

    @staticmethod
    def _reply(text: str) -> None:
        """Have the screen reader say ``text`` now, whatever the setting for finished jobs: it answers what was just pressed, and nothing else in this window would say it."""
        from .announce import announce
        announce(text)

    def _tell_outcome(self, text: str) -> None:
        """Say how a search ended when the cursor isn't moved to its results: at once for the site in use, as a finished job for one out of sight."""
        if self._in_use():
            self._reply(text)
        else:
            self._announce(text)

    def _populate_results(self, new_results, next_page, append):
        if not self._alive:
            return
        from .search import collapse_ao3_series, collapse_erotica_series

        # Erotica fan-out ships a list subclass carrying per-site
        # stats + which archives are exhausted. Pull those off before
        # we flatten to a plain list for the rest of the pipeline.
        new_site_stats = getattr(new_results, "site_stats", None)
        new_exhausted = getattr(new_results, "exhausted_sites", None)
        new_total_sites = getattr(new_results, "total_sites", None)
        if new_exhausted:
            self._exhausted_sites = set(self._exhausted_sites) | set(new_exhausted)
        # Capture the canonical eligible-sites cohort on the initial
        # search. Load More calls run a shrunken fan-out (skip_sites
        # excludes already-exhausted archives), so the eligible set has
        # to come from the first call's ``total_sites`` snapshot.
        if not append and new_total_sites:
            self._initial_eligible_sites = set(new_total_sites)

        # Snapshot ticked URLs before DeleteAllItems blows them away —
        # Load More then rebuilds the list and we re-tick any row whose
        # URL is still present. Without this, the user's selections are
        # silently discarded on every Load More, which is surprising for
        # keyboard workflows that walked the list, ticked rows, and
        # then loaded another page.
        previous_checked_urls: set[str] = set()
        if append:
            for i in self._checked_rows():
                if 0 <= i < len(self.results):
                    u = (self.results[i].get("url") or "").strip()
                    if u:
                        previous_checked_urls.add(u)

        # Keep the raw (uncollapsed) results across load-more so we can
        # re-run collapse on the full set — otherwise parts of the same
        # series that span page boundaries never find each other.
        if append:
            raw = list(self._raw_results or []) + list(new_results)
            raw_added = len(new_results)
        else:
            raw = list(new_results)
            raw_added = len(raw)
        self._raw_results = raw

        if self.site_key == "ao3":
            processed = collapse_ao3_series(raw)
        elif self.site_key == "erotica":
            processed = collapse_erotica_series(raw)
        else:
            processed = list(raw)

        # "Newest first" re-sorts the full accumulated set (not just
        # the new page) so Load More keeps one global date order. The
        # list control is rebuilt from scratch below and checked rows
        # re-tick by URL, so re-ordering between pages is safe.
        if self.site_key == "erotica":
            from .erotica.search import (
                erotica_sort_mode, sort_rows_by_updated,
            )
            sort_choice = (self.last_filters or {}).get("sort", "")
            if sort_choice and erotica_sort_mode(sort_choice) == "date":
                processed = sort_rows_by_updated(processed)

        previous_count = len(self.results) if append else 0
        self.results = processed
        self.next_page = next_page

        ctrl = self.results_ctrl
        ctrl.Freeze()
        try:
            ctrl.DeleteAllItems()
            if self.site_key == "ffn":
                ctrl.DeleteAllColumns()
                for index, (label, width) in enumerate(self._ffn_result_columns()):
                    ctrl.InsertColumn(index, label, width=width)
                directory_rows = bool(self.results and self.results[0].get("kind"))
                ctrl.EnableCheckBoxes(not directory_rows)
            for r in self.results:
                row = ctrl.InsertItem(
                    ctrl.GetItemCount(), self._result_title(r),
                )
                if self.site_key == "ffn" and r.get("kind"):
                    for column, value in enumerate(self._ffn_result_cells(r, self.last_filters)):
                        ctrl.SetItem(row, column, str(value))
                    continue
                # Column 1 = Site. For per-site frames (FFN, AO3, …)
                # the scraper populates ``site`` only on erotica
                # fan-out rows — elsewhere we fall back to the frame's
                # own site key so the column still tells the reader
                # which archive the row came from.
                site_cell = r.get("site") or self.site_key or ""
                ctrl.SetItem(row, 1, str(site_cell))
                ctrl.SetItem(row, 2, r.get("author", "") or "")
                ctrl.SetItem(row, 3, r.get("fandom", "") or "")
                ctrl.SetItem(row, 4, str(r.get("words", "")))
                ctrl.SetItem(row, 5, str(r.get("chapters", "")))
                ctrl.SetItem(row, 6, r.get("rating", "") or "")
                ctrl.SetItem(row, 7, r.get("status", "") or "")
                ctrl.SetItem(row, 8, (r.get("updated") or "")[:10])
            if previous_checked_urls:
                for i, r in enumerate(self.results):
                    if (r.get("url") or "").strip() in previous_checked_urls:
                        ctrl.CheckItem(i, True)
        finally:
            ctrl.Thaw()

        # Track upstream exhaustion across page boundaries so Load More
        # can stay disabled once we know there's nothing left to fetch.
        # Per-site fetch_until_limit ships SearchPage(exhausted=...);
        # the erotica fan-out signals exhaustion when every site in the
        # canonical eligible cohort has been marked exhausted. The
        # earlier ``len(_exhausted_sites) >= len(new_site_stats)`` test
        # was broken across pages — Load More's ``site_stats`` only
        # contains the sites that were still active when the worker
        # ran (i.e. *not* the exhausted ones), so the comparison would
        # spuriously claim "all done" the moment the active set was
        # smaller than the exhausted count, even with rows still to
        # find.
        page_exhausted = bool(getattr(new_results, "exhausted", False))
        all_erotica_exhausted = (
            self.site_key == "erotica"
            and bool(self._initial_eligible_sites)
            and self._exhausted_sites >= self._initial_eligible_sites
        )
        if page_exhausted or all_erotica_exhausted:
            self._upstream_exhausted = True

        self._set_enabled(
            self.load_more_btn,
            not self._upstream_exhausted
            and not self.main_frame._downloading,
        )
        self._set_enabled(
            self.pick_multi_btn,
            bool(self.results) and not self.main_frame._downloading,
        )
        if self.site_key == "ffn":
            from .gui import _announce_label
            self._refresh_ffn_controls()
            _announce_label(self.ffn_scope_ctrl, f"{self.ffn_scope_ctrl.GetLabel()}. {len(self.results)} results.")
        if not self.results:
            nothing = "No results found." if not append else "No more results."
            self._log(nothing)
            if new_site_stats:
                self._log_per_site_stats(new_site_stats)
            # No list to move the cursor to, so the summary box says so,
            # and the screen reader: a search finding nothing used to be
            # a line in the main window's log, which is another window.
            self.summary_ctrl.SetValue(nothing)
            self._tell_outcome(f"{self.site_label}: {nothing[0].lower()}{nothing[1:]}")
            return

        # What the screen reader hears when the cursor isn't moved to the results.
        count = len(self.results)
        if append:
            added = count - previous_count
            focus_row = previous_count if added > 0 else 0
            if added > 0:
                self._log(
                    f"Loaded more. Total {count} rows "
                    f"(+{added})."
                )
                outcome = f"{self.site_label}: loaded {added} more, {count} in all."
            elif raw_added > 0:
                # Series collapse absorbed every new raw row into an
                # existing series row — visible count didn't change but
                # the series rows now have more parts. Log honestly so
                # the user knows the click did something.
                self._log(
                    f"Loaded more. +{raw_added} raw row(s) merged into "
                    "existing series; visible row count unchanged."
                )
                outcome = f"{self.site_label}: loaded more parts of the series already listed."
            else:
                self._log("No more results.")
                outcome = f"{self.site_label}: no more results."
        else:
            focus_row = 0
            self._log(f"Found {count} results.")
            outcome = f"{self.site_label}: found {count} result{'s' if count != 1 else ''}."

        if new_site_stats:
            self._log_per_site_stats(new_site_stats)

        # In the order it always was where the cursor moves, so the
        # screen reader hears the list as it did.
        in_use = self._in_use()
        if in_use:
            ctrl.SetFocus()
        ctrl.Focus(focus_row)
        ctrl.Select(focus_row)
        if not in_use:
            self._announce(outcome)
        elif append and focus_row == 0 and count == previous_count:
            # The cursor goes back to the first row, which says nothing
            # about a Load More that found nothing new.
            self._reply(outcome)

    def _log_per_site_stats(self, stats: dict) -> None:
        """Log a one-line summary of the fan-out: counts per archive
        and any failures. Keeps users informed that, e.g., Dark
        Wanderer is down today even though the rest of the results
        look fine."""
        ok_parts: list[str] = []
        failed: list[str] = []
        for site, info in sorted(stats.items()):
            if not info.get("ok", True):
                failed.append(
                    f"{site}: FAIL ({info.get('error') or 'error'})"
                )
            else:
                count = int(info.get("count", 0) or 0)
                marker = "·exhausted" if info.get("exhausted") else ""
                # A site that succeeded but knows its result is
                # incomplete (e.g. MCStories serving a keyword search
                # from a title index that lost a letter page) reports
                # the caveat next to its count.
                notice = info.get("notice")
                if notice:
                    marker += f"·{notice}"
                ok_parts.append(f"{site}: {count}{marker}")
        if ok_parts:
            self._log("  sites — " + ", ".join(ok_parts))
        if failed:
            self._log("  failures — " + "; ".join(failed))

    # NVDA reads the native ListCtrl checkbox state, so the title is
    # just the title — no "[x] " / "[ ] " text mirror, which used to
    # produce duplicate "checked, x, Title" announcements.

    @staticmethod
    def _result_title(r):
        if r.get("is_series"):
            parts = len(r.get("series_parts") or [])
            return f"[Series · {parts} part(s)] {r['title']}"
        return r.get("title", "")

    def _checked_rows(self) -> list[int]:
        if self.site_key == "ffn" and self.results and self.results[0].get("kind"):
            return []
        return [
            i for i in range(self.results_ctrl.GetItemCount())
            if self.results_ctrl.IsItemChecked(i)
        ]

    def _on_result_checked(self, event):
        # Refresh download-button enable state — going from zero ticks
        # to one should enable it even if no row is wx-selected.
        # NVDA reads the native MSAA tick state directly; the old
        # _refresh_title_prefix re-set the column 0 string to its
        # current value, which made screen readers double-announce.
        self.apply_busy(bool(self.main_frame._downloading))
        event.Skip()

    def _on_results_char_hook(self, event):
        # wxPython's native space-to-toggle on EnableCheckBoxes is
        # flaky across platforms; binding it explicitly guarantees
        # keyboard users can tick the focused row. EVT_LIST_ITEM_CHECKED
        # still fires so the [x] prefix stays consistent.
        if event.GetKeyCode() == wx.WXK_SPACE:
            if self.site_key == "ffn" and self.results and self.results[0].get("kind"):
                event.Skip()
                return
            row = self.results_ctrl.GetFocusedItem()
            if 0 <= row < self.results_ctrl.GetItemCount():
                new_state = not self.results_ctrl.IsItemChecked(row)
                self.results_ctrl.CheckItem(row, new_state)
                return
        event.Skip()

    def _on_result_select(self, event):
        idx = event.GetIndex()
        if 0 <= idx < len(self.results):
            r = self.results[idx]
            summary = r.get("summary", "") or ""
            if r.get("is_series"):
                parts = r.get("series_parts") or []
                part_lines = "\n".join(
                    f"  - {p.get('title', '(untitled)')}" for p in parts
                )
                preview = (
                    f"[Series of {len(parts)} part(s) from search results]\n"
                    f"{summary}\n\n{part_lines}"
                    if part_lines else f"[Series]\n{summary}"
                )
                self.summary_ctrl.SetValue(preview.strip())
                self.show_parts_btn.Enable(bool(parts))
            else:
                self.summary_ctrl.SetValue(summary or "(no summary)")
                self.show_parts_btn.Disable()
            # Delegated to apply_busy so ticks and focus both feed into
            # one consistent rule set.
            self.apply_busy(self.main_frame._downloading)
        event.Skip()

    def _on_search_download(self, *, override_idx=None):
        if self.site_key == "ffn" and self.results and self.results[0].get("kind"):
            self._open_ffn_result()
            return
        # ``override_idx`` is supplied by double-click / Enter activation
        # so an explicit row activation wins over implicit batch state.
        # Without it a user who'd ticked rows 1+2 and then double-clicked
        # row 5 would download 1+2 (ticks beat the explicit activation),
        # which surprised everyone the first time it happened.
        if not self.main_frame._require_save_target():
            return
        if override_idx is not None:
            idx = override_idx
            if idx < 0 or idx >= len(self.results):
                return
        else:
            ticked = self._checked_rows()
            if len(ticked) > 1:
                # Multi-pick batches stay on the legacy global-busy path
                # because they may span multiple sites (erotica fan-out)
                # and the per-site queue can't steer one job across
                # several workers yet.
                if self.main_frame._global_busy:
                    self._log(
                        "Busy with another search or batch — wait for it "
                        "to finish, then try again."
                    )
                    return
                self._download_batch([self.results[i] for i in ticked])
                return
            # Zero or one ticks: act on the tick if present, otherwise on
            # the focused row. Preserves the "arrow down, press Download"
            # flow for users who don't care about multi-select.
            if ticked:
                idx = ticked[0]
            else:
                idx = self.results_ctrl.GetFirstSelected()
            if idx < 0 or idx >= len(self.results):
                return
        picked = self.results[idx]
        url = picked.get("url")
        if not url:
            self._log("Error: selected result has no URL.")
            return
        if picked.get("is_series"):
            # Series runs fan out to many works and still go through
            # the raw-thread global-busy path.
            if self.main_frame._global_busy:
                self._log(
                    "Busy with another search or batch — wait for it to "
                    "finish, then try again."
                )
                return
            self.main_frame._set_busy(True, kind="download")
            self._log(f"Starting series download: {url}")
            # Snapshot params on the main thread (we're inside an
            # event handler) so the worker doesn't read wx widgets.
            dl_params = self.main_frame._snapshot_download_params()
            if picked.get("parts_only"):
                part_urls = [
                    p.get("url")
                    for p in (picked.get("series_parts") or [])
                    if p.get("url")
                ]
                series_name = picked.get("title") or "Series"
                threading.Thread(
                    target=self.main_frame._run_series_merge_download,
                    args=(url,),
                    kwargs={
                        "series_name": series_name,
                        "part_urls": part_urls,
                        "params": dl_params,
                    },
                    daemon=True,
                ).start()
            else:
                threading.Thread(
                    target=self.main_frame._run_series_merge_download,
                    args=(url,),
                    kwargs={"params": dl_params},
                    daemon=True,
                ).start()
            return
        # Single-story pick: route through the per-site queue so a
        # download kicked off from an AO3 search frame doesn't lock
        # the app while an FFN library sweep is running.
        self._log(f"Starting download: {url}")
        dl_params = self.main_frame._snapshot_download_params()
        self.main_frame._enqueue_site_job(
            url,
            lambda u=url, p=dl_params:
                self.main_frame._run_download(u, params=p),
            params=dl_params,
        )

    def _download_batch(self, rows: list[dict]) -> None:
        """Download every ticked row as a batch.

        Series rows flatten into their parts — same policy as
        ``_on_pick_multiple`` — so a user who ticks one standalone row
        and one series row gets every part of the series plus the
        standalone story, all in one queued batch.
        """
        urls: list[str] = []
        for r in rows:
            if r.get("is_series") and r.get("series_parts"):
                for part in r["series_parts"]:
                    if part.get("url"):
                        urls.append(part["url"])
            elif r.get("url"):
                urls.append(r["url"])
        if not urls:
            self._log("Nothing downloadable in the ticked rows.")
            return
        self.main_frame._set_busy(True, kind="download")
        self._log(f"Starting batch download of {len(urls)} ticked stories.")
        # One snapshot reused by every URL in the batch — same
        # rationale as _on_add_from_url_list and the picker handler:
        # the user's settings at click time are the settings the batch
        # gets, even if they change the form mid-download.
        batch_params = self.main_frame._snapshot_download_params()
        threading.Thread(
            target=self.main_frame._run_picked_batch,
            args=(urls, self.site_key),
            kwargs={"params": batch_params},
            daemon=True,
        ).start()

    def _on_result_activated(self):
        # Enter/double-click: series rows open the parts dialog so
        # keyboard-only users can actually see what's inside the series
        # instead of blindly kicking off a multi-part merge.
        idx = self.results_ctrl.GetFirstSelected()
        if 0 <= idx < len(self.results):
            if self.site_key == "ffn" and self.results[idx].get("kind"):
                self._open_ffn_result()
                return
            if self.results[idx].get("is_series"):
                self._on_show_parts()
                return
            # Pass the activated row through as an explicit override so
            # ticks on other rows don't hijack the download into a batch.
            self._on_search_download(override_idx=idx)
            return
        self._on_search_download()

    def _on_pick_multiple(self):
        """Open the author-page-style StoryPickerDialog pre-populated
        with the current search results.

        This gives erotica search the same tick-multiple-and-bulk-
        download flow an author page gets — which is the natural fit
        for "I searched 'femdom' and want to grab ten of these" far
        better than clicking each row and downloading it one at a
        time. Series rows expand into their part list so users can
        tick individual parts too.
        """
        if not self.results or self.main_frame._downloading:
            return
        works = []
        for r in self.results:
            if r.get("is_series") and r.get("series_parts"):
                for part in r["series_parts"]:
                    if part.get("url"):
                        works.append(part)
            elif r.get("url"):
                works.append(r)
        if not works:
            self._log("Nothing downloadable in the current results.")
            return
        title = f"Pick stories — {self.spec['label']}"
        self.main_frame._open_picker(
            title, works, self._handle_picker_selection,
        )

    def _on_browse_forum(self):
        """Open The Mousepad's story sections.

        Hands straight off to the main window, which owns the download
        machinery and already answers the board's address with the
        section list. Keeping one implementation means the button and
        a pasted address can't drift apart.
        """
        self.main_frame._on_browse_mousepad(None)

    def _handle_picker_selection(self, picked_urls):
        """Callback from the picker dialog — kick off a batch download
        of every ticked URL. The MainFrame's busy guard already stops
        the user from triggering a second batch mid-download; we just
        delegate to its existing queue runner so bookmarks, author
        batches, and erotica-picker batches share one code path."""
        if not picked_urls:
            return
        if not self.main_frame._require_save_target():
            return
        if self.main_frame._downloading:
            return
        self.main_frame._set_busy(True, kind="download")
        self._log(
            f"Starting batch download of {len(picked_urls)} picked stories."
        )
        batch_params = self.main_frame._snapshot_download_params()
        threading.Thread(
            target=self.main_frame._run_picked_batch,
            args=(picked_urls, "erotica"),
            kwargs={"params": batch_params},
            daemon=True,
        ).start()

    def _on_show_parts(self):
        idx = self.results_ctrl.GetFirstSelected()
        if idx < 0 or idx >= len(self.results):
            return
        row = self.results[idx]
        if not row.get("is_series"):
            return
        parts = row.get("series_parts") or []
        if not parts:
            # In the summary box and said, rather than a box to close
            # (Matt asked for fewer, 2026-11-30).
            message = "No parts have been loaded for this series yet."
            self.summary_ctrl.SetValue(message)
            self._log(message)
            self._reply(message)
            return
        dlg = SeriesPartsDialog(self, row["title"], parts)
        if dlg.ShowModal() == wx.ID_OK:
            picked = dlg.picked_url()
            # The same check every other download in this window makes.
            # Without it, a part picked before any library folder had
            # been chosen was saved into whichever folder the program
            # happened to be running from.
            if picked and self.main_frame._require_save_target():
                self._log(f"Starting part download: {picked}")
                dl_params = self.main_frame._snapshot_download_params()
                self.main_frame._enqueue_site_job(
                    picked,
                    lambda p=picked, dp=dl_params:
                        self.main_frame._run_download(p, params=dp),
                    params=dl_params,
                )
        dlg.Destroy()

    # ── Close ─────────────────────────────────────────────────

    def _release_busy(self) -> None:
        """Give up this window's claim on the global busy flag.

        Safe from any thread and safe to call more than once: the main
        frame ignores a release from an owner that no longer holds it,
        so a straggling worker cannot unblock a newer operation.
        """
        token = self._busy_token
        if token is None:
            return
        self._busy_token = None
        try:
            self.main_frame._set_busy(False, owner=token)
        except RuntimeError:
            # Main frame torn down; nothing left to unblock.
            pass

    @property
    def searching(self) -> bool:
        """Whether a search or Load More of this site's is running."""
        return self._busy_token is not None

    @property
    def site_label(self) -> str:
        """The site's short name, as the status pane says it."""
        return self._SITE_LABELS.get(self.site_key, self.site_key)

    def stop_search(self, *, say: bool = True) -> bool:
        """Stop the search this site is running, as its Stop Search button and the main window's Stop do; returns whether there was one. ``say`` is False when the caller says so itself.

        The request already sent to the site can't be called back, so its results are dropped when they come (the generation moves on), and the app's busy flag is given up now, so downloads and other searches can start straight away."""
        if not self.searching:
            return False
        self._search_generation += 1
        if not self._running_load_more:
            # Nothing was found, so there is nothing to load more of.
            self.last_query = None
        self._release_busy()
        if say:
            # Answers the Stop Search button, here: the log is the main
            # window's, and the button going back to Search may not be said.
            message = f"Stopped the {self.site_label} search."
            self._log(message)
            self._reply(message)
        return True

    def width_wanted(self) -> int:
        """How wide the form would like to be: its least width, or wider, so that its results list shows every column without scrolling across them."""
        results = self.results_ctrl
        columns = sum(results.GetColumnWidth(column) for column in range(results.GetColumnCount()))
        # Beside the columns: the list's border, its own scroll bar once
        # it holds more results than it shows, and the padding around it.
        beside = (
            results.GetWindowBorderSize().width
            + wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X, results)
            + 2 * self._results_padding
        )
        return max(self.GetSizer().GetMinSize().width, columns + beside)

    def focus_query(self) -> None:
        """Put the cursor in the query box, where Ctrl+1 to Ctrl+5 land (Royal Road's Browse box while it is on a list: see ``_first_box``)."""
        self._first_box().SetFocus()

    def shutdown(self) -> None:
        """The search window is closing: give up this site's search, if one is running, and save its filters for next time.

        Not done when another site is shown instead: a site out of sight keeps its search going, its results and its filters."""
        # Flip _alive first so any worker-thread CallAfter that fires
        # between here and the window's Destroy() short-circuits at its
        # first line.
        self._alive = False
        # A search still running owns the app's busy flag. Releasing it
        # here is what stops a closed search window from leaving every
        # download and search blocked until restart.
        self._release_busy()
        try:
            self.save_state()
        except Exception:
            logger.debug("save_state on close failed", exc_info=True)


def _put_the_cursor_back(window) -> None:
    """Put the cursor back on ``window`` if it has been moved off it and ``window`` can still take it.

    Showing a site's form puts the cursor in it: wxWidgets does that when a page of the book is shown, whatever had the cursor before, on Windows and on Linux. One Down arrow in the Search in box showed AO3 and left the cursor in AO3's query box, where every arrow key after it went, so the box never got past AO3 (Matt, 2026-12-05; the Windows checks saw the same with real keys)."""
    if window is None or wx.Window.FindFocus() is window:
        return
    try:
        can_take_it = bool(window) and window.IsShownOnScreen() and window.IsEnabled()
    except RuntimeError:
        can_take_it = False
    if can_take_it:
        window.SetFocus()


# The sites the search window searches, in the order of the Search menu and
# of Ctrl+1 to Ctrl+5: the key, the name in the Search in box, and the
# function that makes the site's form.
SEARCH_SITES = (
    ("ffn", "FFN", _ffn_search_spec),
    ("ao3", "AO3", _ao3_search_spec),
    ("royalroad", "Royal Road", _royalroad_search_spec),
    ("wattpad", "Wattpad", _wattpad_search_spec),
    ("erotica", "Erotic Story Search", _erotica_search_spec),
)


class SearchArea(wx.Panel):
    """The Search tab: which site to search, and that site's form and results.

    There was a window for each site, five of them at most; Matt asked whether it should open so many (2026-11-30). One ``SearchPanel`` per site lives in a book that shows one at a time, made the first time its site is shown, so switching sites loses nothing."""

    def __init__(self, parent, main_frame, *, on_site_shown=None):
        super().__init__(parent)
        self.main_frame = main_frame
        # Told the site's key and panel whenever a site is shown, so the
        # window can retitle and grow to fit it.
        self._on_site_shown = on_site_shown
        self._panels: dict[str, SearchPanel] = {}
        sizer = wx.BoxSizer(wx.VERTICAL)

        # Which site. No Alt letter: every letter in "Search in" is taken
        # on one site's form or another, and Ctrl+1 to Ctrl+5 choose a
        # site from anywhere in the window.
        site_row = wx.BoxSizer(wx.HORIZONTAL)
        site_row.Add(
            wx.StaticText(self, label="Search in:"),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4,
        )
        self.site_choice = wx.Choice(
            self, choices=[label for _key, label, _spec in SEARCH_SITES],
        )
        self.site_choice.SetName("Search in")
        set_help(
            self.site_choice,
            "Which site to search. Ctrl+1 to Ctrl+5 choose one from "
            "anywhere in this window. Each site keeps its own filters "
            "and results.",
        )
        self.site_choice.Bind(wx.EVT_CHOICE, self._on_site_choice)
        site_row.Add(self.site_choice, 0)
        sizer.Add(site_row, 0, wx.LEFT | wx.TOP | wx.RIGHT, 6)

        # The sites' forms, one showing at a time.
        self.book = wx.Simplebook(self)
        sizer.Add(self.book, 1, wx.EXPAND)
        self.SetSizer(sizer)

    @staticmethod
    def _site_number(site_key) -> int:
        for number, (key, _label, _spec) in enumerate(SEARCH_SITES):
            if key == site_key:
                return number
        raise KeyError(site_key)

    def panel_for(self, site_key, *, make=True):
        """The site's panel, made now if it hasn't been and ``make`` is True (else None)."""
        panel = self._panels.get(site_key)
        if panel is not None or not make:
            return panel
        _key, label, spec_function = SEARCH_SITES[self._site_number(site_key)]
        panel = SearchPanel(self.book, self.main_frame, site_key, spec_function())
        panel.area = self
        self.book.AddPage(panel, label)
        self._panels[site_key] = panel
        return panel

    def panels(self) -> list:
        """Every site's panel made so far."""
        return list(self._panels.values())

    def width_wanted(self) -> int:
        """How wide the area would like to be, for the widest site's form made so far as that form would like (``SearchPanel.width_wanted``). It can be a few pixels more than needed when the site with the widest form is not the one with the most to add."""
        least = self.GetSizer().GetMinSize().width
        more = [panel.width_wanted() - panel.GetSizer().GetMinSize().width for panel in self.panels()]
        return least + max(more, default=0)

    def current_site(self):
        """The key of the site showing, or None before any is."""
        panel = self.book.GetCurrentPage()
        for site_key, made in self._panels.items():
            if made is panel:
                return site_key
        return None

    def show_site(self, site_key, *, focus_query=True):
        """Show the site's form, made now the first time, with the cursor in its query box, or where it was if ``focus_query`` is False; returns its panel."""
        panel = self.panel_for(site_key)
        page = self.book.FindPage(panel)
        cursor_was_on = wx.Window.FindFocus()
        if self.book.GetSelection() != page:
            self.book.ChangeSelection(page)
        self.site_choice.SetSelection(self._site_number(site_key))
        self.Layout()
        if self._on_site_shown is not None:
            self._on_site_shown(site_key, panel)
        if focus_query:
            panel.focus_query()
        else:
            _put_the_cursor_back(cursor_was_on)
        return panel

    def _on_site_choice(self, event):
        """Arrowing through the Search in box shows each site in turn, and leaves the cursor in the box."""
        number = self.site_choice.GetSelection()
        if 0 <= number < len(SEARCH_SITES):
            self.show_site(SEARCH_SITES[number][0], focus_query=False)

    # What the main window asks of every site at once.

    def apply_busy(self, busy) -> None:
        for panel in self.panels():
            try:
                panel.apply_busy(busy)
            except RuntimeError:
                logger.debug("apply_busy on a search panel failed", exc_info=True)

    def save_state(self) -> None:
        for panel in self.panels():
            try:
                panel.save_state()
            except (RuntimeError, AttributeError, OSError):
                logger.debug("save_state on a search panel failed", exc_info=True)

    def stop_searches(self) -> list:
        """Stop every site's running search, for the main window's Stop, which says so; returns the sites' names."""
        return [panel.site_label for panel in self.panels() if panel.stop_search(say=False)]

    def shutdown(self) -> None:
        """The window is closing: every site's panel gives up its search and saves its filters."""
        for panel in self.panels():
            panel.shutdown()

