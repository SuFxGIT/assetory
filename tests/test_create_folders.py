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
            "c3": {"id": "c3", "library_id": "1", "title": "Mission: Impossible", "children": []},  # Kometa name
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
        ("Movies", "Mission Impossible", "collection"),   # the folder-safe name Kometa reads
    ]


def test_library_whose_home_is_unselected_is_ignored():
    """'Movies: French' shares some titles with 'Movies', but most of its
    folders are in 'french movies'. With that folder unticked the library
    must be left alone, not attached to 'Movies'."""
    st = AppState()
    titles = [f"Film {i} ({2000 + i})" for i in range(10)]
    st.snapshot = {
        "libraries": [{"id": "1", "title": "Movies", "type": "movie"},
                      {"id": "21", "title": "Movies: French", "type": "movie"}],
        "items": {f"f{i}": {"ratingKey": f"f{i}", "library_id": "21", "type": "movie",
                            "title": t[:-7], "year": 2000 + i, "folders": [t]} for i, t in enumerate(titles)},
        "collections": {},
    }
    st.snapshot["items"]["m"] = {"ratingKey": "m", "library_id": "1", "type": "movie", "title": "Dune",
                                 "year": 2021, "folders": ["Dune (2021)"]}
    movies = {n: {"folder": n, "poster": None, "seasons": {}} for n in ["Dune (2021)"] + titles[:4]}
    st.asset_index = {"Movies": movies}                         # only Movies is ticked
    st.asset_folders = ["Movies"]
    st._sanitized = {k: A.build_match_maps(v) for k, v in st.asset_index.items()}
    st.all_dirs = {"Movies": set(movies), "french movies": set(titles)}
    st.data_version += 1
    lib_fr = st.snapshot["libraries"][1]
    assert st._lib_assets(lib_fr)[2] is False and st._lib_key(lib_fr) is None
    assert [l["title"] for l in st.sidebar()] == ["Movies"]
    assert all(lib == "Movies" for lib, _, _ in st.missing_folders())


def test_library_maps_to_its_dir_by_words_even_when_empty():
    """'Movies: French' is 'french movies' by name. An empty 'french movies'
    must still win over 'Movies', which shares some of its titles: otherwise
    folder creation would make the French films' folders in Movies."""
    st = AppState()
    titles = [f"Film {i} ({2000 + i})" for i in range(10)]
    st.snapshot = {
        "libraries": [{"id": "1", "title": "Movies", "type": "movie"},
                      {"id": "21", "title": "Movies: French", "type": "movie"},
                      {"id": "22", "title": "TV: Arabic", "type": "show"}],
        "items": {f"f{i}": {"ratingKey": f"f{i}", "library_id": "21", "type": "movie",
                            "title": t[:-7], "year": 2000 + i, "folders": [t]} for i, t in enumerate(titles)},
        "collections": {},
    }
    movies = {n: {"folder": n, "poster": None, "seasons": {}} for n in titles}
    st.asset_index = {"Movies": movies, "french movies": {}, "arabic tv": {}}
    st._sanitized = {k: A.build_match_maps(v) for k, v in st.asset_index.items()}
    st.all_dirs = {"Movies": set(movies), "french movies": set(), "arabic tv": set()}
    st.data_version += 1
    libs = st.snapshot["libraries"]
    st._lib_assets(libs[0])
    assert st._libmap == {"1": "Movies", "21": "french movies", "22": "arabic tv"}
    assert all(lib == "french movies" for lib, _, kind in st.missing_folders() if kind == "title")


def test_content_fallback_never_takes_a_dir_owned_by_name():
    """With no "french movies" dir, "Movies: French" must stay unmapped rather
    than land in "Movies" (owned by the Movies library) by shared titles,
    while two anime libraries still share the unclaimed "anime" dir."""
    st = AppState()
    titles = [f"Film {i} ({2000 + i})" for i in range(10)]
    shows = [f"Show {i} ({2000 + i})" for i in range(10)]
    items = {f"f{i}": {"ratingKey": f"f{i}", "library_id": "21", "type": "movie",
                       "title": t[:-7], "year": 2000 + i, "folders": [t]} for i, t in enumerate(titles)}
    for i, t in enumerate(shows):
        for lib in ("13", "16"):
            items[f"s{lib}{i}"] = {"ratingKey": f"s{lib}{i}", "library_id": lib, "type": "show",
                                   "title": t[:-7], "year": 2000 + i, "folders": [t]}
    st.snapshot = {
        "libraries": [{"id": "1", "title": "Movies", "type": "movie"},
                      {"id": "21", "title": "Movies: French", "type": "movie"},
                      {"id": "13", "title": "TV: Animated Shows", "type": "show"},
                      {"id": "16", "title": "TV: Anime", "type": "show"}],
        "items": items,
        "collections": {},
    }
    movies = {n: {"folder": n, "poster": None, "seasons": {}} for n in titles}
    anime = {n: {"folder": n, "poster": None, "seasons": {}} for n in shows}
    st.asset_index = {"Movies": movies, "anime": anime}
    st._sanitized = {k: A.build_match_maps(v) for k, v in st.asset_index.items()}
    st.all_dirs = {"Movies": set(movies), "anime": set(anime)}
    st.data_version += 1
    st._lib_assets(st.snapshot["libraries"][0])
    assert st._libmap == {"1": "Movies", "21": None, "13": "anime", "16": "anime"}
