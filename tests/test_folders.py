"""Destination folder discovery and creation."""
import pytest

from src.folders import FolderError, create_subfolder, existing_titles, list_subfolders


@pytest.fixture
def assets(tmp_path):
    root = tmp_path / "assets"
    for name in ("Posters", "TV-MUSI", ".hidden"):
        (root / name).mkdir(parents=True)
    (root / "Posters" / "Fallout (2024)").mkdir()
    (root / "Posters" / "Dune (2021)").mkdir()
    return root


class TestListSubfolders:
    def test_lists_alphabetically_ignoring_case(self, assets):
        assert [f.name for f in list_subfolders(assets)] == ["Posters", "TV-MUSI"]

    def test_skips_hidden_directories(self, assets):
        assert ".hidden" not in [f.name for f in list_subfolders(assets)]

    def test_counts_titles_inside(self, assets):
        counts = {f.name: f.title_count for f in list_subfolders(assets)}
        assert counts == {"Posters": 2, "TV-MUSI": 0}

    def test_unmounted_root_is_empty_not_an_error(self, tmp_path):
        # The UI shows an empty state rather than a stack trace.
        assert list_subfolders(tmp_path / "never-mounted") == []


class TestCreateSubfolder:
    def test_creates_and_returns_it(self, assets):
        created = create_subfolder(assets, "Anime")
        assert created.name == "Anime"
        assert (assets / "Anime").is_dir()

    def test_is_idempotent(self, assets):
        create_subfolder(assets, "Anime")
        assert create_subfolder(assets, "Anime").name == "Anime"

    @pytest.mark.parametrize("bad", ["../escape", "../../etc", "a/b", "a\\b", ".."])
    def test_refuses_path_syntax_outright(self, assets, bad):
        # Sanitising these would silently create something else.
        with pytest.raises(FolderError, match="slashes"):
            create_subfolder(assets, bad)
        assert not (assets.parent / "escape").exists()

    @pytest.mark.parametrize("blank", ["", "   ", "..."])
    def test_refuses_names_with_nothing_usable(self, assets, blank):
        with pytest.raises(FolderError):
            create_subfolder(assets, blank)

    def test_reports_an_unmounted_root(self, tmp_path):
        with pytest.raises(FolderError, match="not mounted"):
            create_subfolder(tmp_path / "never-mounted", "Anime")


class TestExistingTitles:
    def test_lists_title_folders(self, assets):
        assert existing_titles(assets, "Posters") == ["Dune (2021)", "Fallout (2024)"]

    def test_missing_subfolder_is_empty(self, assets):
        assert existing_titles(assets, "Nope") == []


def test_folder_kind_groups_libraries():
    from src.folders import folder_kind
    assert [folder_kind(n) for n in ("Movies", "Movies 4K", "french movies", "arabic movies")] == ["movies"] * 4
    assert [folder_kind(n) for n in ("TV Shows", "TV Shows 4K", "anime", "arabic tv")] == ["shows"] * 4
    assert [folder_kind(n) for n in ("Demos", "Music")] == ["other"] * 2
