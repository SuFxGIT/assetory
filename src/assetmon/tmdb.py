"""TMDb v3 client for authoritative season lists, with a 24h on-disk cache."""

import logging
import os
import time

import requests

from .config import CONFIG_DIR, atomic_write_json

log = logging.getLogger("asset-monitor.tmdb")

CACHE_FILE = os.path.join(CONFIG_DIR, "tmdb_cache.json")
CACHE_TTL = 24 * 3600
THROTTLE_SECONDS = 0.25
TIMEOUT = 15


def _load_cache():
    try:
        import json
        with open(CACHE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def fetch_season_sets(tmdb_ids, api_key, on_progress=None):
    """Return {tmdb_id: sorted list of season numbers} (includes 0 for Specials).

    Only cache misses hit the network, throttled to ~4 req/s. When a lookup
    fails, the last list TMDb returned is used, however old; only a show TMDb
    has never answered for is omitted (callers fall back to Plex seasons).
    """
    cache = _load_cache()
    now = time.time()
    out = {}
    dirty = False
    session = requests.Session()

    tmdb_ids = list(tmdb_ids)
    for n, tid in enumerate(tmdb_ids):
        if on_progress and n % 10 == 0:
            on_progress(n, len(tmdb_ids))
        key = str(tid)
        entry = cache.get(key)
        if entry and now - entry.get("fetched_at", 0) < CACHE_TTL:
            out[tid] = entry["seasons"]
            continue
        try:
            r = session.get(
                f"https://api.themoviedb.org/3/tv/{tid}",
                params={"api_key": api_key},
                timeout=TIMEOUT,
            )
            if r.status_code == 429:
                time.sleep(2)
                r = session.get(f"https://api.themoviedb.org/3/tv/{tid}",
                                params={"api_key": api_key}, timeout=TIMEOUT)
            if r.status_code != 200:
                log.warning("TMDb HTTP %d for tv/%s", r.status_code, tid)
                if entry:
                    out[tid] = entry["seasons"]
                continue
            seasons = sorted({s.get("season_number") for s in r.json().get("seasons", [])
                              if isinstance(s.get("season_number"), int)})
            out[tid] = seasons
            cache[key] = {"seasons": seasons, "fetched_at": now}
            dirty = True
            time.sleep(THROTTLE_SECONDS)
        except requests.RequestException as e:
            log.warning("TMDb request failed for tv/%s: %s", tid, e)
            if entry:
                out[tid] = entry["seasons"]

    if dirty:
        try:
            atomic_write_json(CACHE_FILE, cache)
        except OSError as e:
            log.warning("Could not persist TMDb cache: %s", e)
    return out
