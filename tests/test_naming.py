"""Folder naming — must match poster-downloader so both tools agree."""
import pytest

from src.naming import (DEFAULT_FOLDER_FORMAT, build_folder_name, clean_title,
                        poster_stem, sanitize_folder_name)


class TestCleanTitle:
    @pytest.mark.parametrize("raw,expected", [
        ("Fallout", "Fallout"),
        ("Amélie", "Amelie"),
        ("Tom & Jerry", "Tom and Jerry"),
        ("Fallout: Nuka Break", "Fallout Nuka Break"),
        ("Spider-Man (2002)", "Spider-Man 2002"),
    ])
    def test_matches_radarr(self, raw, expected):
        assert clean_title(raw) == expected


class TestBuildFolderName:
    def test_default_format(self):
        assert build_folder_name(DEFAULT_FOLDER_FORMAT, "Fallout", "2024") == "Fallout (2024)"

    def test_collection_format_drops_year(self):
        assert build_folder_name("{CleanTitle}", "Alien Collection", "") == "Alien Collection"

    def test_blank_year_leaves_no_empty_brackets(self):
        assert build_folder_name(DEFAULT_FOLDER_FORMAT, "Fallout", "") == "Fallout"


class TestSanitizeFolderName:
    @pytest.mark.parametrize("raw,expected", [
        ("Fallout (2024)", "Fallout (2024)"),
        ("../../etc/passwd", "etcpasswd"),
        ("bad:name?here*", "badnamehere"),
        ("  padded  ", "padded"),
        ("...", ""),
    ])
    def test_strips_anything_dangerous(self, raw, expected):
        assert sanitize_folder_name(raw) == expected

    def test_never_yields_a_separator(self):
        for raw in ("a/b", "a\\b", "/etc", "C:\\Windows"):
            assert "/" not in sanitize_folder_name(raw)
            assert "\\" not in sanitize_folder_name(raw)


class TestPosterStem:
    def test_cover_is_poster(self):
        assert poster_stem(None) == "poster"

    @pytest.mark.parametrize("season,expected", [(0, "Season00"), (1, "Season01"), (12, "Season12")])
    def test_seasons_are_zero_padded(self, season, expected):
        assert poster_stem(season) == expected


class TestYearDrivenFolderNames:
    """The naming format follows the poster's own data, not its section.

    A collection set mixes both: artwork with no year wants a bare name,
    while its member films must keep "Title (Year)".
    """

    @pytest.mark.parametrize("title,year,expected", [
        ("Star Wars Collection", "", "Star Wars Collection"),
        ("Star Wars", "1977", "Star Wars (1977)"),
        ("The Empire Strikes Back", "1980", "The Empire Strikes Back (1980)"),
        ("Fallout", "2024", "Fallout (2024)"),
    ])
    def test_year_decides_the_brackets(self, title, year, expected):
        fmt = DEFAULT_FOLDER_FORMAT if year else "{CleanTitle}"
        assert build_folder_name(fmt, title, year) == expected
