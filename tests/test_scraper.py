"""Parser tests against real pages captured from ThePosterDB.

These are the tests that matter: when the site changes its markup, the
scraper goes quiet rather than loud, and only a fixture-backed test notices.
"""
import pytest

from src.providers.theposterdb import scraper


class TestSearchUrl:
    def test_lowercases_section(self):
        # section=Shows 302s to the homepage; only lowercase returns results.
        assert "section=shows" in scraper.search_url("Fallout", "Shows")

    def test_rejects_unknown_section(self):
        with pytest.raises(scraper.ScraperError, match="Unknown section"):
            scraper.search_url("Fallout", "people")

    def test_omits_page_one(self):
        assert "page=" not in scraper.search_url("Fallout", "shows")
        assert "page=2" in scraper.search_url("Fallout", "shows", page=2)

    def test_encodes_term(self):
        assert "term=Fallout%3A+Red+Star" in scraper.search_url("Fallout: Red Star", "shows")


class TestParseSearch:
    def test_finds_every_result(self, search_html):
        assert len(scraper.parse_search(search_html, "shows")) == 36

    def test_reads_title_and_year(self, search_html):
        first = scraper.parse_search(search_html, "shows")[0]
        assert first.poster_id == "401216"
        assert first.title == "Fallout"
        assert first.year == "2024"

    def test_na_year_becomes_blank(self, search_html):
        results = {r.poster_id: r for r in scraper.parse_search(search_html, "shows")}
        assert results["96300"].year == ""
        assert results["96300"].display == "Fallout"

    def test_keeps_colons_in_titles(self, search_html):
        titles = [r.title for r in scraper.parse_search(search_html, "shows")]
        assert "Fallout: The Wanderer" in titles

    def test_no_duplicate_ids(self, search_html):
        results = scraper.parse_search(search_html, "shows")
        assert len({r.poster_id for r in results}) == len(results)

    def test_empty_page_yields_nothing(self):
        assert scraper.parse_search("<html><body></body></html>") == []


class TestParsePosterPage:
    def test_reads_title_from_two_title_tags(self, poster_html):
        # The page carries both "… | The Poster Database (TPDb)" and
        # "… Posters | TPDb"; both must normalise to the bare title.
        assert scraper.parse_poster_page(poster_html, "401216").title == "Fallout (2024)"

    def test_finds_every_card(self, poster_html):
        assert len(scraper.parse_poster_page(poster_html, "401216").posters) == 24

    def test_reads_card_detail(self, poster_html):
        first = scraper.parse_poster_page(poster_html, "401216").posters[0]
        assert first.poster_id == "439354"
        assert first.title == "Fallout"
        assert first.year == "2024"
        assert first.season is None
        assert first.uploader == "fwlolx"
        assert first.poster_type == "show"

    def test_builds_anonymous_download_url(self, poster_html):
        first = scraper.parse_poster_page(poster_html, "401216").posters[0]
        assert first.download_url == (
            "https://theposterdb.com/api/assets/439354/download?performed_by=none"
        )

    def test_thumbnail_prefers_webp_from_cdn(self, poster_html):
        first = scraper.parse_poster_page(poster_html, "401216").posters[0]
        assert first.thumb_url.startswith("https://images.theposterdb.com/")
        assert first.thumb_url.endswith(".webp")

    def test_detects_next_page(self, poster_html):
        page = scraper.parse_poster_page(poster_html, "401216")
        assert page.has_next is True
        assert page.has_prev is False

    def test_page_two_has_previous(self, poster_html):
        assert scraper.parse_poster_page(poster_html, "401216", page=2).has_prev is True


class TestParseFilters:
    def test_reads_every_dropdown(self, poster_html):
        filters = scraper.parse_poster_page(poster_html, "401216").filters
        assert set(filters) == set(scraper.FILTER_NAMES)

    def test_season_options_are_per_title(self, poster_html):
        # Fallout has two seasons, so the page offers exactly n/0/1/2.
        seasons = scraper.parse_poster_page(poster_html, "401216").filters["season"]
        assert [o.value for o in seasons] == ["n", "0", "1", "2"]

    def test_marks_the_selected_option(self, poster_html):
        filters = scraper.parse_poster_page(poster_html, "401216").filters
        selected = {
            name: next(o.value for o in opts if o.selected)
            for name, opts in filters.items()
        }
        assert selected == {
            "textless": "Non-Textless", "language": "en",
            "season": "n", "sort": "Downloads", "variation": "orig",
        }


class TestPosterPageUrl:
    def test_carries_filters(self):
        url = scraper.poster_page_url("401216", {"season": "1", "sort": "Downloads"})
        assert "season=1" in url and "sort=Downloads" in url

    def test_drops_blank_filters(self):
        assert scraper.poster_page_url("401216", {"season": "", "sort": "Likes"}) \
            == "https://theposterdb.com/posters/401216?sort=Likes"


class TestSetMembership:
    """Set badges on a poster card: which set, how many posters."""

    def test_reads_set_id_and_count(self, poster_html):
        first = scraper.parse_poster_page(poster_html, "401216").posters[0]
        assert first.set_id == "242979"
        assert first.set_count == 3
        assert first.in_set is True

    def test_detects_linked_sets(self, poster_html):
        first = scraper.parse_poster_page(poster_html, "401216").posters[0]
        assert first.has_linked_sets is True

    def test_a_lone_poster_is_not_in_a_set(self):
        html = """<div class="overlay" data-poster-id="1">
                    <p class="text-break">Solo (2020)</p></div>"""
        poster = scraper.parse_poster_page(html, "1").posters[0]
        assert poster.set_id == ""
        assert poster.set_count == 0
        assert poster.in_set is False

    def test_a_single_poster_set_does_not_count_as_a_set(self):
        # A set of one offers nothing to open, so it should not link.
        html = """<div class="overlay" data-poster-id="1">
                    <p class="text-break">Solo (2020)</p>
                    <a href="https://theposterdb.com/set/99" class="set_poster_count">1</a>
                  </div>"""
        assert scraper.parse_poster_page(html, "1").posters[0].in_set is False


class TestSetUrls:
    def test_set_url(self):
        assert scraper.set_url("242979") == "https://theposterdb.com/set/242979"

    def test_set_download_url(self):
        assert scraper.set_download_url("242979") == \
            "https://theposterdb.com/set/download/242979"


class TestParseSetPage:
    def test_reads_title_and_uploader(self, set_html):
        page = scraper.parse_set_page(set_html, "242979")
        # og:title is "Fallout (2024) Set By fwlolx | TPDb"
        assert page.title == "Fallout (2024)"
        assert page.uploader == "fwlolx"

    def test_groups_posters_by_their_own_set(self, set_html):
        page = scraper.parse_set_page(set_html, "242979")
        assert [(g.set_id, g.count) for g in page.groups] == [("242979", 3), ("256071", 2)]

    def test_requested_set_comes_first(self, set_html):
        # Ask for the linked set and it should lead instead.
        page = scraper.parse_set_page(set_html, "256071")
        assert page.primary.set_id == "256071"
        assert [g.set_id for g in page.additional] == ["242979"]

    def test_totals_every_group(self, set_html):
        assert scraper.parse_set_page(set_html, "242979").total_posters == 5

    def test_keeps_season_numbers(self, set_html):
        primary = scraper.parse_set_page(set_html, "242979").primary
        assert [p.season for p in primary.posters] == [None, 1, 2]

    def test_each_group_offers_a_zip_url(self, set_html):
        page = scraper.parse_set_page(set_html, "242979")
        assert page.primary.download_url.endswith("/set/download/242979")
        assert page.additional[0].download_url.endswith("/set/download/256071")

    def test_empty_page_yields_no_groups(self):
        page = scraper.parse_set_page("<html><body></body></html>", "1")
        assert page.groups == []
        assert page.primary is None
        assert page.total_posters == 0


def _fake_set(*posters) -> scraper.PosterSet:
    return scraper.PosterSet(set_id="1", title="t", posters=list(posters))


def _poster(pid, title="T", year="2020", season=None, ptype="movie") -> scraper.Poster:
    return scraper.Poster(poster_id=pid, title=title, year=year, season=season,
                          uploader="u", thumb_url="", poster_type=ptype)


class TestSetCover:
    """Which poster is the set's headline, so it can be skipped.

    The two set shapes mark it differently: a collection types its artwork
    "collection" while members are "movie"; a show types everything "show"
    and the cover is the one without a season.
    """

    def test_show_set_cover_is_the_seasonless_poster(self, set_html):
        group = scraper.parse_set_page(set_html, "242979").primary
        assert group.cover.poster_id == "439354"
        assert group.cover.season is None
        assert [p.season for p in group.members] == [1, 2]
        assert group.can_skip_cover is True

    def test_collection_set_cover_is_the_collection_artwork(self, collection_set_html):
        group = scraper.parse_set_page(collection_set_html, "390").primary
        assert group.cover.poster_type == "collection"
        assert group.cover.title == "Star Wars Collection"
        assert group.count == 10
        assert len(group.members) == 9

    def test_collection_members_keep_their_years(self, collection_set_html):
        # The films must stay year-bearing: "Star Wars (1977)" is what a
        # media server matches on, not "Star Wars".
        members = scraper.parse_set_page(collection_set_html, "390").primary.members
        assert all(m.year for m in members)
        assert ("Star Wars", "1977") in [(m.title, m.year) for m in members]

    def test_a_set_of_loose_posters_has_no_cover(self):
        group = _fake_set(_poster("1", "A"), _poster("2", "B"))
        assert group.cover is None
        assert group.members == group.posters
        assert group.can_skip_cover is False

    def test_a_lone_poster_cannot_have_its_cover_skipped(self, collection_set_html):
        # The linked sets on this page hold one poster each.
        singles = [g for g in scraper.parse_set_page(collection_set_html, "390").additional
                   if g.count == 1]
        assert singles, "expected at least one single-poster linked set"
        assert all(g.can_skip_cover is False for g in singles)

    def test_cover_only_set_leaves_no_members(self):
        group = _fake_set(_poster("1", "Coll", year="", ptype="collection"))
        assert group.cover is not None
        assert group.members == []
        assert group.can_skip_cover is False

    def test_collection_type_wins_over_season_check(self):
        group = _fake_set(
            _poster("1", "Coll", year="", ptype="collection"),
            _poster("2", "Film", season=1, ptype="movie"),
        )
        assert group.cover.poster_id == "1"
