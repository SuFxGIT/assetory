import os

import pytest

from src.assetmon import cleanup


@pytest.fixture
def tree(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    trash = tmp_path / "trash"
    trash.mkdir()
    monkeypatch.setattr(cleanup, "TRASH_DIR", str(trash))
    for path, files in {
        "anime/Ajin": ["poster.png"],
        "anime/Ajin (2016)": [],
        "Movies/Dune (2021)": ["poster.jpg"],
        "Movies/Gone Film (2019)": ["poster.jpg", "Season01.jpg"],
        "Movies/Some Collection": ["poster.png"],
        "Movies/Notes Only (2020)": ["readme.txt"],
        "Music/Empty Artist": [],
    }.items():
        d = assets / path
        d.mkdir(parents=True)
        for f in files:
            (d / f).write_bytes(b"x")
    index = {"anime": {"Ajin": {}, "Ajin (2016)": {}},
             "Movies": {"Dune (2021)": {}, "Gone Film (2019)": {}, "Some Collection": {}, "Notes Only (2020)": {}}}
    used = {"anime": {"Ajin"}, "Movies": {"Dune (2021)"}}
    return assets, trash, index, used


def test_candidates_reasons(tree):
    assets, _, index, used = tree
    got = {(c["lib"], c["folder"]): c for c in cleanup.find_candidates(str(assets), index, used)}
    assert got[("anime", "Ajin (2016)")]["reason"] == "empty"
    assert got[("anime", "Ajin (2016)")]["detail"] == "duplicate of Ajin"
    assert got[("Music", "Empty Artist")]["reason"] == "empty"          # unscanned folder: empties only
    assert got[("Movies", "Gone Film (2019)")]["reason"] == "not-in-plex"
    assert got[("Movies", "Some Collection")]["reason"] == "unmatched"
    assert ("Movies", "Dune (2021)") not in got                         # used by Plex
    assert ("anime", "Ajin") not in got
    assert ("Movies", "Notes Only (2020)") not in got                   # no images: left alone


def test_trash_and_restore_round_trip(tree):
    assets, trash, index, used = tree
    cands = cleanup.find_candidates(str(assets), index, used)
    moved, failed = cleanup.move_to_trash(
        str(assets), [{"lib": "Movies", "folder": "Gone Film (2019)"}], cands)
    assert not failed and not (assets / "Movies/Gone Film (2019)").exists()
    listed = cleanup.list_trash()
    assert [(i["lib"], i["folder"], i["files"]) for i in listed] == [("Movies", "Gone Film (2019)", 2)]
    restored, failed = cleanup.restore(str(assets), [moved[0]])
    assert not failed and (assets / "Movies/Gone Film (2019)/poster.jpg").exists()
    assert os.listdir(trash) == []                                       # empty batch pruned


def test_only_candidates_can_be_trashed(tree):
    assets, _, index, used = tree
    cands = cleanup.find_candidates(str(assets), index, used)
    moved, failed = cleanup.move_to_trash(str(assets), [
        {"lib": "Movies", "folder": "Dune (2021)"},          # in use
        {"lib": "..", "folder": "etc"},                      # traversal
        {"lib": "Movies", "folder": "../../x"},
    ], cands)
    assert moved == [] and len(failed) == 3
    assert (assets / "Movies/Dune (2021)/poster.jpg").exists()


def test_restore_never_overwrites(tree):
    assets, _, index, used = tree
    cands = cleanup.find_candidates(str(assets), index, used)
    moved, _ = cleanup.move_to_trash(str(assets), [{"lib": "anime", "folder": "Ajin (2016)"}], cands)
    (assets / "anime/Ajin (2016)").mkdir()
    restored, failed = cleanup.restore(str(assets), moved)
    assert restored == [] and "exists" in failed[0]["error"]


def test_purge_expired(tree, monkeypatch):
    _, trash, _, _ = tree
    (trash / "2020-01-01_000000" / "Movies" / "Old").mkdir(parents=True)
    (trash / "2999-01-01_000000" / "Movies" / "New").mkdir(parents=True)
    assert cleanup.purge_expired() == ["2020-01-01_000000"]
    assert os.listdir(trash) == ["2999-01-01_000000"]


def test_misplaced_posters_merge_into_plex_folder(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    monkeypatch.setattr(cleanup, "TRASH_DIR", str(tmp_path / "trash"))
    (assets / "anime/A Little Princess Sara (1985)").mkdir(parents=True)     # Plex's folder, empty
    (assets / "anime/A Little Princess Sara").mkdir()
    (assets / "anime/A Little Princess Sara/poster.png").write_bytes(b"x")
    index = {"anime": {"A Little Princess Sara (1985)": {}, "A Little Princess Sara": {}}}
    plex = {"anime": {"A Little Princess Sara (1985)"}}
    used = {"anime": {"A Little Princess Sara (1985)"}}
    cands = cleanup.find_candidates(str(assets), index, used, plex)
    assert [(c["folder"], c["reason"], c["merge_from"]) for c in cands] == \
        [("A Little Princess Sara (1985)", "misplaced", "A Little Princess Sara")]
    merged, failed = cleanup.merge(str(assets), [{"lib": "anime", "folder": "A Little Princess Sara (1985)"}], cands)
    assert not failed and (assets / "anime/A Little Princess Sara (1985)/poster.png").exists()
    assert not (assets / "anime/A Little Princess Sara").exists()


def test_placeholder_folders_are_kept(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    monkeypatch.setattr(cleanup, "TRASH_DIR", str(tmp_path / "trash"))
    (assets / "Movies/Heat (1995)").mkdir(parents=True)        # empty, Plex's folder: keep
    (assets / "Movies/Old Leftover (2001)").mkdir()            # empty, nothing uses it
    index = {"Movies": {"Heat (1995)": {}, "Old Leftover (2001)": {}}}
    cands = cleanup.find_candidates(str(assets), index, {"Movies": {"Heat (1995)"}},
                                    {"Movies": {"Heat (1995)"}})
    assert [c["folder"] for c in cands] == ["Old Leftover (2001)"]


def test_collection_art_is_never_merged_into_a_film(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    monkeypatch.setattr(cleanup, "TRASH_DIR", str(tmp_path / "trash"))
    (assets / "Movies/Batman (1989)").mkdir(parents=True)       # the film's Plex folder, empty
    (assets / "Movies/Batman").mkdir()                          # the collection's art
    (assets / "Movies/Batman/poster.jpg").write_bytes(b"x")
    index = {"Movies": {"Batman (1989)": {}, "Batman": {}}}
    cands = cleanup.find_candidates(
        str(assets), index,
        used={"Movies": {"Batman (1989)", "Batman"}},
        plex_names={"Movies": {"Batman (1989)"}},
        collection_folders={"Movies": {"Batman"}})
    assert not [c for c in cands if c["reason"] == "misplaced"]
