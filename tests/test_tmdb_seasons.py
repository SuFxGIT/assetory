"""Seasons come from TMDb: stale-cache fallback and tagged extra season files."""
import json

import requests

from src.assetmon import state as state_mod
from src.assetmon import tmdb


class _Resp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload


def _session(responses):
    class S:
        def get(self, url, params=None, timeout=None):
            r = responses[url.rsplit("/", 1)[1]]
            if isinstance(r, Exception):
                raise r
            return r
    return S


def test_failed_lookup_keeps_last_tmdb_list(tmp_path, monkeypatch):
    cache = tmp_path / "tmdb_cache.json"
    # Both entries are older than the TTL, so both are looked up again.
    cache.write_text(json.dumps({"1": {"seasons": [0, 1], "fetched_at": 0},
                                 "2": {"seasons": [1, 2], "fetched_at": 0}}))
    monkeypatch.setattr(tmdb, "CACHE_FILE", str(cache))
    monkeypatch.setattr(tmdb, "THROTTLE_SECONDS", 0)
    monkeypatch.setattr(tmdb.requests, "Session", _session({
        "1": _Resp(404),
        "2": requests.ConnectionError("down"),
        "3": _Resp(500),
    }))
    out = tmdb.fetch_season_sets([1, 2, 3], "key")
    assert out == {1: [0, 1], 2: [1, 2]}   # 3 was never answered: Plex fallback


def _state(item_seasons, disk_seasons, source="tmdb"):
    st = state_mod.AppState()
    item = {"ratingKey": "7", "type": "show", "title": "1883", "year": 2021,
            "library_id": "2", "seasons": item_seasons, "season_source": source}
    st.snapshot = {"libraries": [{"id": "2"}], "items": {"7": item}, "collections": {}}
    entry = {"poster": "TV/1883/poster.jpg", "poster_mtime": 1,
             "seasons": {n: f"TV/1883/Season{n:02d}.jpg" for n in disk_seasons},
             "seasons_mtime": {}}
    st._lib_assets = lambda lib: ({"1883": entry}, {}, True)
    st._candidates = lambda it: ["1883"]
    st._search = lambda *a: None
    st._fallback_folder = lambda it: None
    return st


def test_extra_season_file_is_tagged_not_counted(monkeypatch):
    monkeypatch.setattr(state_mod.assets_mod, "find_entry", lambda idx, s, c: idx["1883"])
    detail = _state([0, 1], [0, 1, 2]).item_seasons("7")
    assert [(s["season"], s["tag"]) for s in detail["seasons"]] == \
        [(0, None), (1, None), (2, "Not on TMDb")]


def test_extra_tag_names_plex_without_tmdb(monkeypatch):
    monkeypatch.setattr(state_mod.assets_mod, "find_entry", lambda idx, s, c: idx["1883"])
    detail = _state([1], [1, 3], source=None).item_seasons("7")
    assert detail["seasons"][-1]["tag"] == "Not in Plex"


def test_dashboard_sums_posters_seasons_and_collections(monkeypatch, tmp_path):
    monkeypatch.setattr(state_mod.activity, "read", lambda *a: [
        {"kind": "poster", "count": 3, "level": "info"},
        {"kind": "sync", "count": 0, "level": "info"},
        {"kind": "sync", "count": 0, "level": "error"},
    ])
    st = state_mod.AppState()
    st.snapshot = {"libraries": [], "items": {}, "collections": {}, "synced_at": "x"}
    st.sidebar = lambda: [{"id": "2", "title": "TV Shows", "type": "show",
                           "collections": [{"poster": True}, {"poster": False}]}]
    st.library_items = lambda lid: [
        {"title": "A", "year": 2001, "poster": True, "seasons": {"present": 2, "total": 3}},
        {"title": "B", "year": None, "poster": False, "seasons": {"present": 0, "total": 1}},
    ]
    d = st.dashboard()
    lib = d["libraries"][0]
    assert (lib["titles"], lib["with_poster"], lib["missing_sample"]) == (2, 1, ["B"])
    assert lib["seasons"] == {"present": 2, "total": 4}
    assert (lib["collections"], lib["collections_with_poster"]) == (2, 1)
    assert d["week"] == {"posters_saved": 3, "syncs": 1, "thumb_cleanups": 0, "errors": 1}
