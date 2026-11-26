"""Tests for writing posters to disk — the half that can damage a library."""
import pytest

from src import downloader
from src.downloader import DownloadError, resolve_destination, write_poster

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 64


class TestExtensionFromMagic:
    @pytest.mark.parametrize("data,expected", [
        (PNG, "png"), (JPG, "jpg"), (WEBP, "webp"),
        (b"\x00\x01\x02\x03", "jpg"),  # unknown falls back to the common case
    ])
    def test_detects_type(self, data, expected):
        assert downloader._ext_from_magic(data) == expected


class TestResolveDestination:
    def test_builds_nested_path(self, tmp_path):
        assert resolve_destination(tmp_path, "Posters", "Fallout (2024)") \
            == tmp_path.resolve() / "Posters" / "Fallout (2024)"

    @pytest.mark.parametrize("subfolder,folder", [
        ("../../etc", "passwd"),
        ("Posters", "../../../etc"),
        ("..", ".."),
    ])
    def test_refuses_to_escape_the_asset_root(self, tmp_path, subfolder, folder):
        root = tmp_path / "assets"
        root.mkdir()
        with pytest.raises(DownloadError, match="outside the asset folder"):
            resolve_destination(root, subfolder, folder)


class TestWritePoster:
    def test_creates_folders_and_writes(self, tmp_path):
        result = write_poster(PNG, tmp_path / "Posters" / "Fallout (2024)", "poster")
        assert result.path.name == "poster.png"
        assert result.path.read_bytes() == PNG
        assert result.bytes_written == len(PNG)
        assert result.replaced is False

    def test_season_posters_use_their_own_stem(self, tmp_path):
        result = write_poster(PNG, tmp_path / "Fallout (2024)", "Season02")
        assert result.path.name == "Season02.png"

    def test_replacing_reports_it(self, tmp_path):
        dest = tmp_path / "Fallout (2024)"
        write_poster(PNG, dest, "poster")
        assert write_poster(PNG, dest, "poster").replaced is True

    def test_removes_a_stale_different_extension(self, tmp_path):
        dest = tmp_path / "Fallout (2024)"
        write_poster(JPG, dest, "poster")
        assert (dest / "poster.jpg").exists()

        result = write_poster(PNG, dest, "poster")
        assert result.path.name == "poster.png"
        assert not (dest / "poster.jpg").exists(), "stale jpg should be cleared"
        assert result.replaced is True

    def test_leaves_other_seasons_alone(self, tmp_path):
        dest = tmp_path / "Fallout (2024)"
        write_poster(PNG, dest, "Season01")
        write_poster(PNG, dest, "Season02")
        assert (dest / "Season01.png").exists()
        assert (dest / "Season02.png").exists()

    def test_leaves_no_part_file_behind(self, tmp_path):
        dest = tmp_path / "Fallout (2024)"
        write_poster(PNG, dest, "poster")
        assert list(dest.glob("*.part")) == []


def test_replacing_clears_case_and_padding_variants(tmp_path):
    from src.downloader import write_poster
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 16
    (tmp_path / "Poster.JPG").write_bytes(b"x")
    (tmp_path / "season1.jpg").write_bytes(b"x")
    (tmp_path / "Season10.jpg").write_bytes(b"x")
    write_poster(png, tmp_path, "poster")
    write_poster(png, tmp_path, "Season01")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Season01.png", "Season10.jpg", "poster.png"]
