from src.assetmon import assets as A
from src.assetmon.state import AppState


def make_state():
    st = AppState()
    st.snapshot = {
        "libraries": [{"id": "1", "title": "Movies", "type": "movie"},
                      {"id": "9", "title": "Home Videos", "type": "movie"}],
        "items": {
            "a": {"ratingKey": "a", "library_id": "1", "type": "movie", "title": "Dune",
                  "year": 2021, "folders": ["Dune (2021)"]},                     # has a folder
            "b": {"ratingKey": "b", "library_id": "1", "type": "movie", "title": "Heat",
                  "year": 1995, "folders": ["Heat (1995) {imdb-tt0113277}"]},     # missing
            "c": {"ratingKey": "c", "library_id": "1", "type": "movie", "title": "No Folder",
                  "year": 2000, "folders": []},                                  # Plex gave none
            "d": {"ratingKey": "d", "library_id": "9", "type": "movie", "title": "Party",
                  "year": 2019, "folders": ["Party (2019)"]},                    # library unmapped
        },
        "collections": {
            "c1": {"id": "c1", "library_id": "1", "title": "Dune Collection", "children": ["a"]},   # missing
            "c2": {"id": "c2", "library_id": "1", "title": "Dune (2021)", "children": []},          # has one
            "c3": {"id": "c3", "library_id": "1", "title": "AC/DC Films", "children": []},          # unusable name
        },
    }
    st.asset_index = {"Movies": {"Dune (2021)": {"folder": "Dune (2021)", "poster": None,
                                                 "seasons": {}, "poster_mtime": 0}}}
    st._sanitized = {k: A.build_match_maps(v) for k, v in st.asset_index.items()}
    st.data_version += 1
    return st


def test_missing_folders_titles_then_collections():
    assert make_state().missing_folders() == [
        ("Movies", "Heat (1995) {imdb-tt0113277}", "title"),
        ("Movies", "Dune Collection", "collection"),
    ]
