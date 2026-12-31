"""Minimal Plex HTTP API client (read-only), with pagination."""

import logging
import os
import posixpath
from datetime import datetime, timezone

import requests

log = logging.getLogger("asset-monitor.plex")

PAGE_SIZE = 200
TIMEOUT = 30


class PlexError(Exception):
    pass


class PlexClient:
    def __init__(self, url, token):
        if not url or not token:
            raise PlexError("Plex URL and token are not configured")
        self.base = url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "X-Plex-Token": token,
            "X-Plex-Product": "Asset Monitor",
        })

    def _get(self, path, params=None, headers=None):
        try:
            r = self.session.get(self.base + path, params=params, headers=headers, timeout=TIMEOUT)
        except requests.RequestException as e:
            raise PlexError(f"Cannot reach Plex at {self.base}: {e}") from e
        if r.status_code == 401:
            raise PlexError("Plex rejected the token (401)")
        if r.status_code >= 400:
            raise PlexError(f"Plex returned HTTP {r.status_code} for {path}")
        try:
            return r.json().get("MediaContainer", {})
        except ValueError as e:
            raise PlexError(f"Plex returned non-JSON for {path}") from e

    def _paginated(self, path, params=None):
        start = 0
        while True:
            headers = {
                "X-Plex-Container-Start": str(start),
                "X-Plex-Container-Size": str(PAGE_SIZE),
            }
            container = self._get(path, params=params, headers=headers)
            items = container.get("Metadata", []) or []
            yield from items
            start += len(items)
            total = int(container.get("totalSize", container.get("size", 0)) or 0)
            if not items or start >= total:
                return

    def libraries(self):
        container = self._get("/library/sections")
        out = []
        for d in container.get("Directory", []) or []:
            if d.get("type") in ("movie", "show"):
                out.append({"id": str(d["key"]), "title": d.get("title", ""), "type": d["type"]})
        return out


def _media_dir_basenames(metadata):
    """Basenames of the media directories, mirroring Kometa's asset_folders matching."""
    names = []
    for media in metadata.get("Media", []) or []:
        for part in media.get("Part", []) or []:
            file = part.get("file")
            if file:
                name = posixpath.basename(posixpath.dirname(file.replace("\\", "/")))
                if name and name not in names:
                    names.append(name)
    for loc in metadata.get("Location", []) or []:
        path = loc.get("path")
        if path:
            name = posixpath.basename(path.replace("\\", "/").rstrip("/"))
            if name and name not in names:
                names.append(name)
    return names


def _tmdb_id(metadata):
    for guid in metadata.get("Guid", []) or []:
        gid = guid.get("id", "")
        if gid.startswith("tmdb://"):
            try:
                return int(gid[len("tmdb://"):])
            except ValueError:
                return None
    return None


def _fetch_show_folders(client, rating_keys):
    """Media dir basenames per show, via batched /library/metadata/{id,id,...} calls.

    The section listing (/library/sections/{key}/all?type=2) does not include
    Location, so show folders must come from the metadata endpoint.
    """
    folders = {}
    chunk_size = 100
    for i in range(0, len(rating_keys), chunk_size):
        chunk = rating_keys[i:i + chunk_size]
        container = client._get(f"/library/metadata/{','.join(chunk)}",
                                headers={"X-Plex-Container-Size": str(chunk_size)})
        for md in container.get("Metadata", []) or []:
            folders[str(md["ratingKey"])] = _media_dir_basenames(md)
    return folders


def fetch_snapshot(url, token, on_library=None):
    """Pull libraries, items, seasons, and collections into one snapshot dict.

    ``on_library(done, total, title, detail="")`` reports where the read is.
    """
    client = PlexClient(url, token)
    libraries = client.libraries()
    items = {}
    collections = {}

    for n, lib in enumerate(libraries):
        if on_library:
            on_library(n, len(libraries), lib.get("title", ""), "")
        lib_id = lib["id"]
        item_type = 1 if lib["type"] == "movie" else 2
        for md in client._paginated(f"/library/sections/{lib_id}/all",
                                    params={"type": item_type, "includeGuids": 1}):
            rk = str(md["ratingKey"])
            items[rk] = {
                "ratingKey": rk,
                "library_id": lib_id,
                "type": lib["type"],
                "title": md.get("title", ""),
                "year": md.get("year"),
                "folders": _media_dir_basenames(md),
                "tmdb_id": _tmdb_id(md),
                "seasons": [],
                "season_source": "plex",
            }

        if lib["type"] == "show":
            show_rks = [rk for rk, it in items.items() if it["library_id"] == lib_id]
            for rk, names in _fetch_show_folders(client, show_rks).items():
                if rk in items:
                    items[rk]["folders"] = names

            # One paginated stream of every season in the library (index 0 = Specials)
            for md in client._paginated(f"/library/sections/{lib_id}/all", params={"type": 3}):
                parent = str(md.get("parentRatingKey", ""))
                idx = md.get("index")
                if parent in items and isinstance(idx, int) and idx not in items[parent]["seasons"]:
                    items[parent]["seasons"].append(idx)
            for it in items.values():
                if it["library_id"] == lib_id:
                    it["seasons"].sort()

        colls = list(client._paginated(f"/library/sections/{lib_id}/collections"))
        for i, md in enumerate(colls):
            if on_library and i % 5 == 0:
                on_library(n, len(libraries), lib.get("title", ""),
                           f"collections {i:,} / {len(colls):,}")
            crk = str(md["ratingKey"])
            children = []
            for child in client._paginated(f"/library/collections/{crk}/children"):
                children.append(str(child["ratingKey"]))
            collections[crk] = {
                "id": crk,
                "library_id": lib_id,
                "title": md.get("title", ""),
                "children": children,
            }

    log.info("Plex sync: %d libraries, %d items, %d collections",
             len(libraries), len(items), len(collections))
    return {
        "libraries": libraries,
        "items": items,
        "collections": collections,
        "synced_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
