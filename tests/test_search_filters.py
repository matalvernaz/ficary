"""Search URL building + filter resolution — pure functions, no network."""

import pytest

from ficary.search import (
    _build_ao3_search_url,
    _build_rr_search_url,
    _build_search_url,
    _parse_ao3_results,
    _parse_results,
    _resolve_filter,
    AO3_RATING,
    FFN_GENRE,
    FFN_RATING,
    FFN_STATUS,
    collapse_ao3_series,
)


class TestFFNFilterResolution:
    def test_labels_resolve_to_ids(self):
        assert _resolve_filter("K", FFN_RATING, "rating") == 1
        assert _resolve_filter("complete", FFN_STATUS, "status") == 2
        assert _resolve_filter("romance", FFN_GENRE, "genre") == 2

    def test_labels_are_case_insensitive(self):
        assert _resolve_filter("k+", FFN_RATING, "rating") == 2
        assert _resolve_filter("COMPLETE", FFN_STATUS, "status") == 2

    def test_raw_numeric_id_is_accepted(self):
        assert _resolve_filter("3", FFN_GENRE, "genre") == 3

    def test_unknown_value_raises(self):
        with pytest.raises(ValueError):
            _resolve_filter("neverseen", FFN_GENRE, "genre")


class TestFFNSearchURL:
    def test_bare_query_url(self):
        url = _build_search_url("harry", {})
        assert url.startswith("https://www.fanfiction.net/search/?")
        assert "keywords=harry" in url
        assert "type=story" in url

    def test_filters_append_params(self):
        url = _build_search_url(
            "harry",
            {"rating": "K", "status": "complete", "genre": "romance"},
        )
        assert "censorid=1" in url
        assert "statusid=2" in url
        assert "genreid=2" in url


class TestAO3SearchURL:
    def test_bare_query_url(self):
        url = _build_ao3_search_url("harry", {})
        assert url.startswith("https://archiveofourown.org/works/search?")
        assert "work_search" in url

    def test_rating_filter_translates(self):
        url = _build_ao3_search_url("harry", {"rating": "Teen"})
        # Teen resolves to 11 in AO3_RATING
        assert "rating_ids" in url
        assert str(AO3_RATING["teen"]) in url

    def test_freetext_word_count_passes_through(self):
        url = _build_ao3_search_url(
            "harry", {"word_count": "1000-5000", "fandom": "Harry Potter"},
        )
        assert "word_count" in url
        # Spaces are encoded, + or %20 both valid
        assert "Harry" in url and "Potter" in url


class TestPagination:
    def test_ffn_page_one_has_no_ppage(self):
        url = _build_search_url("harry", {})
        assert "ppage=" not in url

    def test_ffn_higher_page_adds_ppage(self):
        url = _build_search_url("harry", {}, page=3)
        assert "ppage=3" in url

    def test_ffn_sort_translates(self):
        url = _build_search_url("harry", {"sort": "favorites"})
        assert "sortid=4" in url

    def test_ao3_page_one_has_no_page(self):
        url = _build_ao3_search_url("harry", {})
        assert "page=" not in url

    def test_ao3_higher_page_adds_page(self):
        url = _build_ao3_search_url("harry", {}, page=2)
        assert "page=2" in url

    def test_rr_higher_page_adds_page(self):
        url = _build_rr_search_url("magic", {}, page=4)
        assert "page=4" in url


class TestAO3ResultParsing:
    def test_series_membership_appears_in_results(self, ao3_search_html):
        results = _parse_ao3_results(ao3_search_html)
        with_series = [r for r in results if r.get("series")]
        assert with_series, "expected at least one result with series info"
        first = with_series[0]["series"][0]
        assert first["id"].isdigit()
        assert first["url"].startswith("https://archiveofourown.org/series/")
        assert first["name"]


class TestCollapseSeries:
    def test_lone_series_work_stays_as_work(self):
        # A work that's in a series but is the only part appearing in
        # the results should stay as a regular work row — promoting it
        # to a "series" label hides the work's own title behind the
        # series title with no other parts to show alongside it.
        results = [
            {
                "title": "Part One",
                "author": "A",
                "url": "u1",
                "summary": "",
                "words": "1000",
                "chapters": "1",
                "rating": "T",
                "fandom": "",
                "status": "Complete",
                "series": [
                    {"id": "99", "name": "Saga", "url": "s/99", "part": 1},
                ],
            },
        ]
        collapsed = collapse_ao3_series(results)
        assert len(collapsed) == 1
        assert collapsed[0].get("is_series") is not True
        assert collapsed[0]["title"] == "Part One"

    def test_multi_membership_work_stays_as_work(self):
        results = [
            {
                "title": "Part",
                "series": [
                    {"id": "1", "name": "A", "url": "s/1", "part": 1},
                    {"id": "2", "name": "B", "url": "s/2", "part": 3},
                ],
            },
        ]
        collapsed = collapse_ao3_series(results)
        assert collapsed == results

    def test_parts_of_same_series_merge_into_one_row(self):
        results = [
            {"title": "P1", "series": [{"id": "7", "name": "S", "url": "s/7"}]},
            {"title": "P2", "series": [{"id": "7", "name": "S", "url": "s/7"}]},
            {"title": "Standalone", "series": []},
        ]
        collapsed = collapse_ao3_series(results)
        assert len(collapsed) == 2
        series_row = next(r for r in collapsed if r.get("is_series"))
        assert len(series_row["series_parts"]) == 2


class TestCollapseLiteroticaSeries:
    def test_two_parts_same_slug_collapse(self):
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "Sample Story Ch. 06",
                "author": "Author1",
                "url": "https://www.literotica.com/s/sample-story-ch-06",
                "rating": "4.7", "fandom": "Fetish", "summary": "",
            },
            {
                "title": "Standalone Story",
                "author": "someone",
                "url": "https://www.literotica.com/s/standalone-story",
                "rating": "4", "fandom": "Mature", "summary": "",
            },
            {
                "title": "Sample Story Ch. 07",
                "author": "Author1",
                "url": "https://www.literotica.com/s/sample-story-ch-07",
                "rating": "4.6", "fandom": "Fetish", "summary": "",
            },
        ]
        collapsed = collapse_literotica_series(results)
        # Two parts collapse, standalone is preserved separately
        assert len(collapsed) == 2
        series_row = next(r for r in collapsed if r.get("is_series"))
        assert series_row["title"] == "Sample Story"
        assert series_row["parts_only"] is True
        assert len(series_row["series_parts"]) == 2
        assert series_row["series_id"] == "lit:sample-story"

    def test_lone_chapter_stays_as_work(self):
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "Lone Part Ch. 03",
                "author": "X",
                "url": "https://www.literotica.com/s/lone-part-ch-03",
            },
        ]
        collapsed = collapse_literotica_series(results)
        assert len(collapsed) == 1
        assert collapsed[0].get("is_series") is not True

    def test_different_authors_do_not_collapse(self):
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "Shared Slug Ch. 01",
                "author": "A",
                "url": "https://www.literotica.com/s/shared-slug-ch-01",
            },
            {
                "title": "Shared Slug Ch. 02",
                "author": "B",
                "url": "https://www.literotica.com/s/shared-slug-ch-02",
            },
        ]
        collapsed = collapse_literotica_series(results)
        assert len(collapsed) == 2
        assert all(not r.get("is_series") for r in collapsed)

    def test_bare_title_adopted_as_part_one(self):
        # Literotica's convention: Part 1 is posted with no suffix, then
        # Pt. 02 / Ch. 02 / etc. show up later. The bare-titled work
        # needs to be grouped with its own subsequent parts.
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "Miss Abby Pt. 02",
                "author": "Author1",
                "url": "https://www.literotica.com/s/miss-abby-pt-02",
            },
            {
                "title": "Miss Abby",
                "author": "Author1",
                "url": "https://www.literotica.com/s/miss-abby",
            },
        ]
        collapsed = collapse_literotica_series(results)
        assert len(collapsed) == 1
        row = collapsed[0]
        assert row.get("is_series") is True
        assert len(row["series_parts"]) == 2
        # The bare-titled work should be ordered first (part 1)
        assert row["series_parts"][0]["url"].endswith("/miss-abby")
        assert row["series_parts"][1]["url"].endswith("/miss-abby-pt-02")

    def test_dash_number_suffix_collapses(self):
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "Housewife Comes Out - 5",
                "author": "Author1",
                "url": "https://www.literotica.com/s/housewife-comes-out-5",
            },
            {
                "title": "Housewife Comes Out - 6",
                "author": "Author1",
                "url": "https://www.literotica.com/s/housewife-comes-out-6",
            },
        ]
        collapsed = collapse_literotica_series(results)
        assert len(collapsed) == 1
        assert collapsed[0].get("is_series") is True
        assert len(collapsed[0]["series_parts"]) == 2

    def test_rr_query_takes_precedence_over_list_browse(self):
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url("chickens", {"list": "rising stars"})
        assert "/fictions/search?" in url
        assert "title=chickens" in url

    def test_rr_list_browse_with_empty_query_uses_list_endpoint(self):
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url("", {"list": "rising stars"})
        assert url.endswith("/fictions/rising-stars"), url

    def test_rr_list_browse_keeps_the_page_and_leaves_tags_out(self):
        # Asked on 2026-12-05, a Royal Road list given tagsAdd came back
        # unchanged: a list takes a page and a genre, nothing else.
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url(
            "", {"list": "best rated", "tags": "progression,magic"},
            page=3,
        )
        assert url.endswith("/fictions/best-rated?page=3"), url

    def test_rr_search_default_uses_search_endpoint(self):
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url("dungeon", {})
        assert "/fictions/search?" in url
        assert "title=dungeon" in url

    def test_rr_stub_with_completion_label_shows_combined(self):
        from ficary.search import _parse_rr_results
        html = '''
        <div class="fiction-list-item">
          <h2 class="fiction-title"><a href="/fiction/1/x">X</a></h2>
          <span class="label">Original</span>
          <span class="label">COMPLETED</span>
          <span class="label">STUB</span>
        </div>
        '''
        results = _parse_rr_results(html)
        assert len(results) == 1
        assert results[0]["status"] == "Complete (Stubbed)"
        assert results[0].get("_stubbed_unknown") is False

    def test_rr_stub_without_completion_flagged_for_enrichment(self):
        from ficary.search import _parse_rr_results
        html = '''
        <div class="fiction-list-item">
          <h2 class="fiction-title"><a href="/fiction/1/x">X</a></h2>
          <span class="label">Original</span>
          <span class="label">STUB</span>
        </div>
        '''
        results = _parse_rr_results(html)
        assert results[0]["status"] == "Stubbed"
        assert results[0]["_stubbed_unknown"] is True

    def test_rr_item_without_title_link_skipped_silently(self):
        """A malformed card (no recognisable title link) should drop the
        row rather than crash the whole search. Users reporting ``zero
        results`` is a visible, diagnosable failure; a crashed search
        silently loses the UI."""
        from ficary.search import _parse_rr_results
        html = '''
        <div class="fiction-list-item">
          <h2 class="fiction-title"><span>Broken — no anchor</span></h2>
        </div>
        <div class="fiction-list-item">
          <h2 class="fiction-title"><a href="/fiction/2/y">Y</a></h2>
        </div>
        '''
        results = _parse_rr_results(html)
        # One valid row survives, one broken row dropped — never crash.
        assert len(results) == 1
        assert results[0]["url"].endswith("/fiction/2/y")

    def test_annual_year_slugs_not_treated_as_series(self):
        # /s/foo-2023 and /s/foo-2024 are common for annual one-shots.
        # Without a chapter marker in the title, they should NOT be
        # collapsed into a series.
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "New Year's Eve 2023",
                "author": "Author1",
                "url": "https://www.literotica.com/s/new-years-eve-2023",
            },
            {
                "title": "New Year's Eve 2024",
                "author": "Author1",
                "url": "https://www.literotica.com/s/new-years-eve-2024",
            },
        ]
        collapsed = collapse_literotica_series(results)
        assert len(collapsed) == 2
        assert all(not r.get("is_series") for r in collapsed)

    def test_bare_title_not_adopted_when_group_already_has_part_1(self):
        # Edge: standalone `/s/foo` coexists with a later unrelated serial
        # `/s/foo-ch-01, /s/foo-ch-02` by the same author. The standalone
        # should stay standalone — its slug stem collision with the serial
        # is accidental, and the serial already has its own explicit
        # chapter 1.
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "Foo",
                "author": "Author1",
                "url": "https://www.literotica.com/s/foo",
            },
            {
                "title": "Foo Ch. 01",
                "author": "Author1",
                "url": "https://www.literotica.com/s/foo-ch-01",
            },
            {
                "title": "Foo Ch. 02",
                "author": "Author1",
                "url": "https://www.literotica.com/s/foo-ch-02",
            },
        ]
        collapsed = collapse_literotica_series(results)
        # One standalone row + one collapsed series row (2 parts)
        assert len(collapsed) == 2
        series_row = next(r for r in collapsed if r.get("is_series"))
        assert len(series_row["series_parts"]) == 2
        standalone = next(r for r in collapsed if not r.get("is_series"))
        assert standalone["title"] == "Foo"

    def test_compact_p_suffix_collapses(self):
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "Under the Heels of Eleonora Vane P3",
                "author": "Author1",
                "url": "https://www.literotica.com/s/under-the-heels-of-eleonora-vane-p3",
            },
            {
                "title": "Under the Heels of Eleonora Vane P4",
                "author": "Author1",
                "url": "https://www.literotica.com/s/under-the-heels-of-eleonora-vane-p4",
            },
        ]
        collapsed = collapse_literotica_series(results)
        assert len(collapsed) == 1
        assert collapsed[0].get("is_series") is True

    def test_prefix_chapter_title_collapses(self):
        """Titles where the chapter marker LEADS — ``"Chapter 2. The
        Package"`` instead of ``"The Package Ch. 02"`` — are now a
        first-class match. Earlier the suffix-only regex missed the
        whole class, so two prefix-style chapters of the same work
        appeared as two unrelated rows."""
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "Chapter 2. The Package",
                "author": "Beardfaceman",
                "url": "https://www.literotica.com/s/the-package-ch-02",
            },
            {
                "title": "Chapter 3. The Package",
                "author": "Beardfaceman",
                "url": "https://www.literotica.com/s/the-package-ch-03",
            },
        ]
        collapsed = collapse_literotica_series(results)
        assert len(collapsed) == 1
        series = collapsed[0]
        assert series.get("is_series") is True
        # Base title is the meaningful portion that follows the
        # marker — without this the row would label itself "" and
        # the user would see an empty series title.
        assert series["title"] == "The Package"

    def test_chapter_range_title_still_groups(self):
        """``"Ch. 16-18"`` covers a range; we still take the first
        number as the part anchor so range chapters sort alongside
        single ones in the same series."""
        from ficary.search import collapse_literotica_series
        results = [
            {
                "title": "Punishment Of Nonagon Ch. 15",
                "author": "electrify_books",
                "url": "https://www.literotica.com/s/punishment-of-nonagon-ch-15",
            },
            {
                "title": "Punishment Of Nonagon Ch. 16-18",
                "author": "electrify_books",
                "url": "https://www.literotica.com/s/punishment-of-nonagon-ch-16-18",
            },
        ]
        collapsed = collapse_literotica_series(results)
        assert len(collapsed) == 1
        assert collapsed[0].get("is_series") is True


class TestCollapseLushstoriesSeries:
    """Lush titles whose slug doesn't follow the canonical ``-N``
    convention — the ``schoolgirl-chapter-4-...`` / ``new-beginnings-
    ...-ch-12`` cases that left chapter rows un-collapsed in
    real-world results. Title-based fallback path."""

    def test_title_based_collapse_groups_chapter_siblings(self):
        from ficary.search import collapse_lushstories_series
        results = [
            {
                "title": "Schoolgirl Chapter 4 The Guidance Counselor",
                "author": "",
                "url": (
                    "https://www.lushstories.com/stories/femdom/"
                    "schoolgirl-chapter-4-the-guidance-counselor"
                ),
                "site": "lushstories",
            },
            {
                "title": "Schoolgirl Chapter 5 The Headmaster",
                "author": "",
                "url": (
                    "https://www.lushstories.com/stories/femdom/"
                    "schoolgirl-chapter-5-the-headmaster"
                ),
                "site": "lushstories",
            },
        ]
        collapsed = collapse_lushstories_series(results)
        assert len(collapsed) == 1, (
            f"expected one merged series row, got: {collapsed}"
        )
        assert collapsed[0].get("is_series") is True

    def test_url_slug_path_still_works(self):
        """The canonical ``slug-2`` / ``slug-3`` shape continues to
        collapse — title fallback is additive, not a replacement."""
        from ficary.search import collapse_lushstories_series
        results = [
            {
                "title": "Foo",
                "url": "https://www.lushstories.com/stories/erotic/foo",
                "site": "lushstories",
            },
            {
                "title": "Foo 2",
                "url": "https://www.lushstories.com/stories/erotic/foo-2",
                "site": "lushstories",
            },
            {
                "title": "Foo 3",
                "url": "https://www.lushstories.com/stories/erotic/foo-3",
                "site": "lushstories",
            },
        ]
        collapsed = collapse_lushstories_series(results)
        # foo + foo-2 + foo-3 collapse to one series via the URL-slug
        # path (needs 2+ explicit -N siblings before adopting the bare
        # slug as part 1).
        assert len(collapsed) == 1
        assert collapsed[0].get("is_series") is True


class TestDedupErotica:
    """Exact-duplicate rows from per-site search HTML — Literotica's
    tag listings sometimes render the same work as both a series card
    and a chapter card, both with ``itemListElement`` markup. Without
    a dedup pass the merged result set shows the same title twice in
    a row, as Matt's "Angelica the Latex Mob Wife" report demonstrated."""

    def test_identical_url_rows_dropped(self):
        from ficary.search import collapse_erotica_series
        results = [
            {
                "title": "Angelica the Latex Mob Wife",
                "author": "Shield2",
                "url": "https://www.literotica.com/s/angelica-the-latex-mob-wife",
                "site": "literotica",
                "fandom": "BDSM",
            },
            {
                "title": "Angelica the Latex Mob Wife",
                "author": "Shield2",
                "url": "https://www.literotica.com/s/angelica-the-latex-mob-wife",
                "site": "literotica",
                "fandom": "BDSM",
            },
        ]
        collapsed = collapse_erotica_series(results)
        assert len(collapsed) == 1

    def test_same_title_author_site_different_url_dropped(self):
        """Even when URLs differ slightly (a series-card link vs.
        a chapter-card link both labelled with the same title), the
        identity key (title + author + site) catches them."""
        from ficary.search import collapse_erotica_series
        results = [
            {
                "title": "Angelica the Latex Mob Wife",
                "author": "Shield2",
                "url": "https://www.literotica.com/s/angelica-the-latex-mob-wife",
                "site": "literotica",
            },
            {
                "title": "Angelica the Latex Mob Wife",
                "author": "Shield2",
                "url": "https://www.literotica.com/series/se/12345",
                "site": "literotica",
            },
        ]
        collapsed = collapse_erotica_series(results)
        assert len(collapsed) == 1

    def test_dedup_preserves_distinct_works(self):
        """Different titles by the same author on the same site stay
        as distinct rows."""
        from ficary.search import collapse_erotica_series
        results = [
            {
                "title": "Work A",
                "author": "shared-author",
                "url": "https://www.literotica.com/s/work-a",
                "site": "literotica",
            },
            {
                "title": "Work B",
                "author": "shared-author",
                "url": "https://www.literotica.com/s/work-b",
                "site": "literotica",
            },
        ]
        collapsed = collapse_erotica_series(results)
        assert len(collapsed) == 2

    def test_dedup_runs_after_collapse(self):
        """The dedup pass executes downstream of the series collapse,
        so a collapsed series row's title doesn't clash with the part
        rows it absorbed — only standalone duplicates are dropped."""
        from ficary.search import collapse_erotica_series
        results = [
            {
                "title": "Foo Ch. 02",
                "author": "Author1",
                "url": "https://www.literotica.com/s/foo-ch-02",
                "site": "literotica",
            },
            {
                "title": "Foo Ch. 03",
                "author": "Author1",
                "url": "https://www.literotica.com/s/foo-ch-03",
                "site": "literotica",
            },
        ]
        collapsed = collapse_erotica_series(results)
        # Two chapter rows -> one series row. No duplicate-row drop
        # should have fired between them.
        assert len(collapsed) == 1
        assert collapsed[0].get("is_series") is True


class TestExpandedRRFilters:
    def test_genres_label_resolves_to_tagsadd(self):
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url(
            "dungeon", {"genres": "Fantasy, Sci-fi"},
        )
        assert "tagsAdd=fantasy" in url
        assert "tagsAdd=sci_fi" in url

    def test_tags_picked_label_resolves_to_tagsadd(self):
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url(
            "dungeon", {"tags_picked": "LitRPG, Progression"},
        )
        assert "tagsAdd=litrpg" in url
        assert "tagsAdd=progression" in url

    def test_warnings_label_resolves_to_tagsadd(self):
        # Royal Road reads a warning as a tag (asked on 2026-12-05 it
        # took no notice of warningsAdd), and Gore is Graphic Violence
        # there now.
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url(
            "dungeon", {"warnings": "Gore, Profanity"},
        )
        assert "tagsAdd=graphic_violence" in url
        assert "tagsAdd=profanity" in url
        assert "warningsAdd" not in url

    def test_raw_slug_passthrough(self):
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url(
            "dungeon", {"tags_picked": "raw_unknown_slug"},
        )
        # Unknown labels are passed through verbatim — power users
        # hand-typing RR slugs shouldn't be blocked by the canonical list.
        assert "tagsAdd=raw_unknown_slug" in url

    def test_duplicate_slugs_deduped_across_sources(self):
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url(
            "dungeon",
            {"genres": "Fantasy", "tags_picked": "Fantasy", "tags": "fantasy"},
        )
        # Fantasy appears once across genres/tags_picked/free-text.
        assert url.count("tagsAdd=fantasy") == 1

    def test_numeric_bounds_pass_through(self):
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url(
            "dungeon",
            {
                "min_words": "50000",
                "max_words": "500000",
                "min_pages": "200",
                "min_rating": "4.2",
            },
        )
        # A bound in words is sent as pages, at 275 words to the page
        # (the site took no notice of minWords on 2026-12-05). 50,000
        # words is 182 pages, so the 200-page bound is the tighter one;
        # 500,000 words is 1,818 pages.
        assert "minPages=200" in url
        assert "maxPages=1818" in url
        assert "Words=" not in url
        assert "minRating=4.2" in url

    def test_min_rating_out_of_range_raises(self):
        import pytest
        from ficary.search import _build_rr_search_url
        with pytest.raises(ValueError):
            _build_rr_search_url("x", {"min_rating": "9.0"})

    def test_min_words_non_numeric_raises(self):
        import pytest
        from ficary.search import _build_rr_search_url
        with pytest.raises(ValueError):
            _build_rr_search_url("x", {"min_words": "lots"})

    def test_list_browse_takes_the_genre_and_leaves_warnings_out(self):
        # A list is narrowed by genre=, and by nothing else.
        from ficary.search import _build_rr_search_url
        url = _build_rr_search_url(
            "", {
                "list": "rising stars",
                "genres": "Fantasy",
                "warnings": "Gore",
            },
        )
        assert url.endswith("/fictions/rising-stars?genre=fantasy"), url


class TestAO3CategoryAndLanguage:
    def test_category_resolves(self):
        from ficary.search import _build_ao3_search_url
        url = _build_ao3_search_url("foo", {"category": "m/m"})
        # m/m is id 23 — urlencode escapes the [] in the param name.
        assert "category_ids" in url
        assert "=23" in url

    def test_language_label_resolves_to_code(self):
        from ficary.search import _build_ao3_search_url
        url = _build_ao3_search_url("foo", {"language": "French"})
        assert "language_id" in url
        assert "fr" in url

    def test_language_raw_code_passes_through(self):
        from ficary.search import _build_ao3_search_url
        url = _build_ao3_search_url("foo", {"language": "ja"})
        assert "ja" in url


class TestFFNGenre2:
    def test_second_genre_adds_genreid2(self):
        from ficary.search import _build_search_url
        url = _build_search_url(
            "foo", {"genre": "romance", "genre2": "angst"},
        )
        assert "genreid=2" in url
        assert "genreid2=10" in url


class TestLiteroticaCategory:
    def test_category_overrides_query(self, monkeypatch):
        # We don't want to hit the network; stub the session.get.
        import ficary.search as S

        captured = {}

        class FakeResp:
            status_code = 200
            text = "<html></html>"

        class FakeSession:
            def get(self, url, timeout=30, allow_redirects=True):
                captured["url"] = url
                return FakeResp()

        class FakeRequests:
            @staticmethod
            def Session(impersonate="chrome"):
                return FakeSession()

        monkeypatch.setattr(S, "curl_requests", FakeRequests)
        S.search_literotica("ignored", category="Loving Wives")
        assert "loving-wives" in captured["url"]

    def test_category_unknown_label_falls_back_to_slug(self, monkeypatch):
        import ficary.search as S

        captured = {}

        class FakeResp:
            status_code = 200
            text = "<html></html>"

        class FakeSession:
            def get(self, url, timeout=30, allow_redirects=True):
                captured["url"] = url
                return FakeResp()

        class FakeRequests:
            @staticmethod
            def Session(impersonate="chrome"):
                return FakeSession()

        monkeypatch.setattr(S, "curl_requests", FakeRequests)
        S.search_literotica("", category="Cuckold Husband")
        # Unknown → slugified ("cuckold-husband").
        assert "cuckold-husband" in captured["url"]


# search.literotica.com results use schema.org microdata; two cards, one
# a series part, mirroring the real markup (property/typeof attrs, hashed
# ai_* classes omitted since the parser must not depend on them).
_LIT_SEARCH_RESULTS_HTML = """
<div typeof="ItemList" vocab="http://schema.org/">
  <meta content="2" property="numberOfItems"/>
  <div class="panel ai_gJ" property="itemListElement" typeof="CreativeWork"
       resource="https://www.literotica.com/s/you-stupid-slut-pt-01">
    <meta content="https://www.literotica.com/s/you-stupid-slut-pt-01" property="url"/>
    <a class="ai_ii" href="https://www.literotica.com/s/you-stupid-slut-pt-01">
      <h4>You Stupid Slut Pt. 01</h4></a>
    <meta content="You Stupid Slut Pt. 01" property="name"/>
    <div class="ai_ij"><p property="headline">Lara meets Ms. Baker.</p></div>
    <a class="ai_in" href="https://www.literotica.com/authors/Fibaro/works"
       property="author copyrightHolder accountablePerson">
      <meta content="Fibaro" property="name"/><span>by</span><span>Fibaro</span></a>
    <a href="https://www.literotica.com/c/mind-control"><span>Mind Control</span></a>
  </div>
  <div class="panel ai_gJ" property="itemListElement" typeof="CreativeWork"
       resource="https://www.literotica.com/s/another-tale">
    <meta content="https://www.literotica.com/s/another-tale" property="url"/>
    <a class="ai_ii" href="https://www.literotica.com/s/another-tale"><h4>Another Tale</h4></a>
    <meta content="Another Tale" property="name"/>
    <div class="ai_ij"><p property="headline">A different story.</p></div>
    <a class="ai_in" href="https://www.literotica.com/authors/Someone/works"
       property="author copyrightHolder accountablePerson">
      <meta content="Someone" property="name"/></a>
    <a href="https://www.literotica.com/c/bdsm"><span>BDSM</span></a>
  </div>
</div>
"""

# The intermittent soft-throttle answer: small page, no result cards.
_LIT_SEARCH_THROTTLE_HTML = "<html><body><div>please try again</div></body></html>"

# Genuine no-results: no cards, but large (full search chrome) — over the
# throttle byte threshold so the code treats it as a real empty answer.
_LIT_SEARCH_EMPTY_HTML = "<html><body>" + ("x" * 130_000) + "</body></html>"


def _fake_lit_requests(monkeypatch, responses):
    """Stub ``ficary.search.curl_requests`` so each ``Session().get`` pops
    the next body from ``responses``. Returns a dict recording the hit
    URLs and total GET count, so tests can assert routing and retries."""
    import ficary.search as S

    rec = {"urls": [], "calls": 0}
    queue = list(responses)

    class FakeResp:
        status_code = 200

        def __init__(self, text):
            self.text = text

    class FakeSession:
        def get(self, url, timeout=30, allow_redirects=True):
            rec["urls"].append(url)
            rec["calls"] += 1
            body = queue.pop(0) if queue else responses[-1]
            return FakeResp(body)

    class FakeRequests:
        @staticmethod
        def Session(impersonate="chrome"):
            return FakeSession()

    monkeypatch.setattr(S, "curl_requests", FakeRequests)
    monkeypatch.setattr(S.time, "sleep", lambda *a, **k: None)
    return rec


class TestLiteroticaKeywordSearch:
    def test_parse_search_results_microdata(self):
        import ficary.search as S

        rows = S._parse_literotica_search_results(_LIT_SEARCH_RESULTS_HTML)
        assert len(rows) == 2
        first = rows[0]
        assert first["title"] == "You Stupid Slut Pt. 01"
        assert first["author"] == "Fibaro"          # "by" prefix stripped
        assert first["summary"] == "Lara meets Ms. Baker."
        assert first["url"].endswith("/s/you-stupid-slut-pt-01")
        assert first["fandom"] == "Mind Control"

    def test_query_without_category_hits_search_host(self, monkeypatch):
        import ficary.search as S

        rec = _fake_lit_requests(monkeypatch, [_LIT_SEARCH_RESULTS_HTML])
        rows = S.search_literotica("you stupid slut")
        # Routed to the keyword host, not the tag-browse subdomain.
        assert rec["urls"] and rec["urls"][0].startswith(S.LIT_SEARCH_BASE)
        assert "tags.literotica.com" not in rec["urls"][0]
        assert "query=you" in rec["urls"][0]
        assert [r["title"] for r in rows] == [
            "You Stupid Slut Pt. 01", "Another Tale",
        ]

    def test_category_still_uses_tag_host(self, monkeypatch):
        import ficary.search as S

        rec = _fake_lit_requests(monkeypatch, ["<html></html>"])
        S.search_literotica("you stupid slut", category="Loving Wives")
        assert "tags.literotica.com" in rec["urls"][0]
        assert rec["urls"][0].startswith(S.LIT_TAGS_BASE)

    def test_throttle_shell_is_retried(self, monkeypatch):
        import ficary.search as S

        # Two throttle shells, then a real results page.
        rec = _fake_lit_requests(monkeypatch, [
            _LIT_SEARCH_THROTTLE_HTML,
            _LIT_SEARCH_THROTTLE_HTML,
            _LIT_SEARCH_RESULTS_HTML,
        ])
        rows = S.search_literotica("you stupid slut")
        assert rec["calls"] == 3
        assert len(rows) == 2

    def test_genuine_empty_is_not_retried(self, monkeypatch):
        import ficary.search as S

        rec = _fake_lit_requests(monkeypatch, [_LIT_SEARCH_EMPTY_HTML])
        rows = S.search_literotica("no such story anywhere")
        # Large empty page → real no-results; don't burn the retry budget.
        assert rec["calls"] == 1
        assert rows == []

    def test_throttle_exhausts_attempts_then_empty(self, monkeypatch):
        import ficary.search as S

        rec = _fake_lit_requests(
            monkeypatch, [_LIT_SEARCH_THROTTLE_HTML] * 10,
        )
        rows = S.search_literotica("you stupid slut")
        assert rec["calls"] == S._LIT_SEARCH_ATTEMPTS
        assert rows == []
