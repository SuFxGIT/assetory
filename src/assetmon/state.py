"""In-memory application state: Plex snapshot + asset index + status assembly."""

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from urllib.parse import quote

from . import __version__
from . import activity
from . import assets as assets_mod
from . import plex as plex_mod
from . import tmdb as tmdb_mod
from .config import CONFIG_DIR, atomic_write_json, get_settings

log = logging.getLogger("asset-monitor.state")

STATE_FILE = os.path.join(CONFIG_DIR, "state.json")


def _size(n):
    """1.2 MB / 340 KB / 512 B, for activity summaries."""
    if n >= 1_048_576:
        return f"{n / 1_048_576:.1f} MB"
    if n >= 1024:
        return f"{round(n / 1024)} KB"
    return f"{n} B"



def _words(name):
    """Order-free word set of a name: "Movies: French" and "french movies" match."""
    return frozenset(re.findall(r"[a-z0-9]+", assets_mod.nfc(name).lower()))

class AppState:
    def __init__(self):
        self._lock = threading.RLock()
        self._sync_lock = threading.Lock()
        self.snapshot = None          # Plex snapshot dict (see plex.fetch_snapshot)
        self.asset_index = {}
        self.asset_folders = None     # selected top-level dirs at last scan (None = all)
        self.all_dirs = {}            # every top-level dir -> child names (for mapping)
        self._sanitized = {}          # {lib_dir_key: {sanitized_name: entry}}
        self._libmap = {}             # {library_id: asset dir key | None}
        self._libmap_version = -1
        self.data_version = 1
        self.syncing = False
        self.last_sync_error = None
        self.last_attempt = 0.0       # time.time() of the last sync attempt
        self.last_cleanup = 0.0       # time.time() of the last thumbnail cleanup
        self.last_cleanup_result = None  # {"removed": n, "freed": bytes}
        self.watcher_mode = "disabled"

    # ---------- persistence ----------

    def load(self):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "items" in data:
                with self._lock:
                    self.snapshot = data
                log.info("Loaded persisted Plex snapshot from %s (synced %s)",
                         STATE_FILE, data.get("synced_at"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            log.warning("Could not load persisted state: %s", e)
        self.rescan_assets()

    def _persist(self):
        try:
            atomic_write_json(STATE_FILE, self.snapshot)
        except OSError as e:
            log.warning("Could not persist state: %s", e)

    # ---------- mutation ----------

    def bump(self):
        with self._lock:
            self.data_version += 1

    def rescan_assets(self):
        """Full assets scan; bumps data_version only if something changed."""
        settings, _ = get_settings()
        folders = settings["asset_folders"]
        new_index = assets_mod.scan_assets(
            settings["assets_dir"],
            include=set(folders) if folders is not None else None)
        all_dirs = assets_mod.list_dir_names(settings["assets_dir"])
        with self._lock:
            changed = (new_index != self.asset_index or folders != self.asset_folders
                       or all_dirs != self.all_dirs)
            if changed:
                self.asset_index = new_index
                self.asset_folders = folders
                self.all_dirs = all_dirs
                self._sanitized = {k: assets_mod.build_match_maps(v)
                                   for k, v in new_index.items()}
                self.data_version += 1
        if changed:
            log.info("Asset index updated: %d library dirs, %d folders (selection: %s)",
                     len(new_index), sum(len(v) for v in new_index.values()),
                     "all" if folders is None else ", ".join(folders))
        return changed

    def sync(self):
        """Plex (+TMDb) sync followed by an asset rescan. Returns False if already running."""
        if not self._sync_lock.acquire(blocking=False):
            return False
        self.syncing = True
        self.last_attempt = time.time()
        try:
            settings, _ = get_settings()
            snapshot = plex_mod.fetch_snapshot(settings["plex_url"], settings["plex_token"])
            if settings["source"] == "tmdb" and settings["tmdb_api_key"]:
                self._apply_tmdb_seasons(snapshot, settings["tmdb_api_key"])
            with self._lock:
                self.snapshot = snapshot
                self.data_version += 1
                self.last_sync_error = None
            self._persist()
            self.rescan_assets()
            activity.record(
                "sync",
                f"Synced with Plex: {len(snapshot['libraries'])} libraries, "
                f"{len(snapshot['items']):,} titles, {len(snapshot['collections']):,} collections")
            if get_settings()[0]["create_asset_folders"]:
                self.create_missing_folders(trigger="after sync")
        except Exception as e:
            log.error("Sync failed: %s", e)
            activity.record("sync", f"Plex sync failed: {e}", level="error")
            with self._lock:
                self.last_sync_error = str(e)
        finally:
            self.syncing = False
            self._sync_lock.release()
        return True

    @staticmethod
    def _apply_tmdb_seasons(snapshot, api_key):
        shows = [it for it in snapshot["items"].values()
                 if it["type"] == "show" and it.get("tmdb_id")]
        season_sets = tmdb_mod.fetch_season_sets([s["tmdb_id"] for s in shows], api_key)
        applied = 0
        for show in shows:
            seasons = season_sets.get(show["tmdb_id"])
            if seasons:
                show["seasons"] = seasons
                show["season_source"] = "tmdb"
                applied += 1
        log.info("TMDb seasons applied to %d/%d shows", applied, len(shows))

    def used_folders(self):
        """{asset library dir: set(folder)} that a Plex title or collection
        matches, the same way the Libraries view finds their posters."""
        used = {}
        with self._lock:
            if not self.snapshot:
                return used
            libs = {l["id"]: l for l in self.snapshot["libraries"]}

            def mark(lib, candidates):
                idx, sanitized, found = self._lib_assets(lib)
                if not found:
                    return
                entry = assets_mod.find_entry(idx, sanitized, candidates)
                if entry:
                    used.setdefault(self._lib_key(lib), set()).add(entry["folder"])

            for item in self.snapshot["items"].values():
                lib = libs.get(item["library_id"])
                if lib:
                    # Every folder a title could use counts, not only the best
                    # match: Kometa may read any of them.
                    for cand in self._candidates(item):
                        mark(lib, [cand])
            for coll in self.snapshot["collections"].values():
                lib = libs.get(coll["library_id"])
                if not lib:
                    continue
                idx, _, found = self._lib_assets(lib)
                folder = assets_mod.kometa_folder_name(coll["title"])
                if found and folder in idx:
                    used.setdefault(self._lib_key(lib), set()).add(folder)
        return used

    def missing_folders(self):
        """[(asset library dir, folder, kind)] for Plex titles and collections
        with no asset folder, kind being "title" or "collection".

        Named the way Kometa's create_asset_folders names them: a title after
        its media folder, a collection after its name. They go in the asset
        library the Libraries view maps the Plex library to. Skipped: libraries
        with no asset folder, titles whose media folder Plex does not report,
        and names that are not a single plain folder name.
        """
        def usable(name):
            return (name and name not in (".", "..") and not name.startswith(".")
                    and not any(c in name for c in ("/", "\\", "\x00")))

        out, seen = [], set()
        with self._lock:
            if not self.snapshot:
                return out
            libs = {l["id"]: l for l in self.snapshot["libraries"]}

            def consider(lib, candidates, folder, kind):
                idx, sanitized, found = self._lib_assets(lib)
                key = self._lib_key(lib)
                if not found or not key:
                    return
                if kind == "collection":
                    if folder in idx:      # Kometa reads exactly this name
                        return
                elif assets_mod.find_entry(idx, sanitized, candidates):
                    return
                folder = assets_mod.nfc(folder or "").strip()
                if usable(folder) and (key, folder) not in seen:
                    seen.add((key, folder))
                    out.append((key, folder, kind))

            for item in self.snapshot["items"].values():
                lib = libs.get(item["library_id"])
                if lib:
                    consider(lib, self._candidates(item), (item.get("folders") or [""])[0], "title")
            for coll in self.snapshot["collections"].values():
                lib = libs.get(coll["library_id"])
                if lib:
                    consider(lib, None, assets_mod.kometa_folder_name(coll["title"]), "collection")
        return sorted(out, key=lambda x: (x[0].lower(), x[2] != "title", x[1].lower()))

    def create_missing_folders(self, trigger=""):
        """Create the folders missing_folders() lists.

        Returns the created folders as "library/folder" strings, and records
        them in the activity log.
        """
        settings, _ = get_settings()
        base = settings["assets_dir"]
        created, failed = [], []
        for lib, folder, kind in self.missing_folders():
            path = os.path.join(base, lib, folder)
            if not os.path.isdir(os.path.join(base, lib)):
                continue
            try:
                os.mkdir(path)
                created.append(f"{lib}/{folder}" + (" (collection)" if kind == "collection" else ""))
            except FileExistsError:
                pass
            except OSError as e:
                failed.append(f"{lib}/{folder}: {e}")
                log.warning("Could not create asset folder %s: %s", path, e)
        if created:
            log.info("Created %d empty asset folders for titles and collections without one", len(created))
            activity.record("folders",
                            f"Created {len(created)} empty asset folder{'s' if len(created) != 1 else ''}",
                            created, trigger=trigger)
            self.rescan_assets()
        if failed:
            activity.record("folders", f"Could not create {len(failed)} asset folders", failed,
                            trigger=trigger, level="error")
        return [c.removesuffix(" (collection)") for c in created]

    def plex_folder_names(self):
        """{asset library dir: set(folder)} named exactly like a Plex media
        folder — the names Kometa looks for."""
        names = {}
        with self._lock:
            if not self.snapshot:
                return names
            libs = {l["id"]: l for l in self.snapshot["libraries"]}
            for item in self.snapshot["items"].values():
                lib = libs.get(item["library_id"])
                if not lib:
                    continue
                self._lib_assets(lib)
                key = self._lib_key(lib)
                if key:
                    names.setdefault(key, set()).update(
                        assets_mod.nfc(f) for f in item.get("folders", []))
        return names

    def collection_folders(self):
        """{asset library dir: {Kometa folder: collection title}} for every Plex
        collection, whether the folder exists yet or not. These hold (or
        should hold) collection art: never merged into a title, and the
        target of a misplaced collection poster."""
        out = {}
        with self._lock:
            if not self.snapshot:
                return out
            libs = {l["id"]: l for l in self.snapshot["libraries"]}
            for coll in self.snapshot["collections"].values():
                lib = libs.get(coll["library_id"])
                if not lib:
                    continue
                _, _, found = self._lib_assets(lib)
                if not found:
                    continue
                out.setdefault(self._lib_key(lib), {})[
                    assets_mod.kometa_folder_name(coll["title"])] = coll["title"]
        return out

    def asset_index_snapshot(self):
        with self._lock:
            return dict(self.asset_index)

    def poster_paths(self):
        """Every poster and season-poster path in the current asset index."""
        with self._lock:
            rels = []
            for lib in self.asset_index.values():
                for entry in lib.values():
                    if entry.get("poster"):
                        rels.append(entry["poster"])
                    rels.extend(entry.get("seasons", {}).values())
            return rels

    def cleanup_thumbs(self, trigger=""):
        from . import thumbs
        settings, _ = get_settings()
        removed, freed = thumbs.cleanup(settings["assets_dir"], self.poster_paths())
        if removed or trigger == "Clean now":
            activity.record("thumbnails",
                            f"Removed {removed:,} stale thumbnails ({_size(freed)})"
                            if removed else "Thumbnail cache checked: nothing stale",
                            trigger=trigger)
        with self._lock:
            self.last_cleanup = time.time()
            self.last_cleanup_result = {"removed": removed, "freed": freed}
        return removed, freed

    # ---------- status / payloads ----------

    def status(self):
        with self._lock:
            snapshot = self.snapshot
            return {
                "version": __version__,
                "data_version": self.data_version,
                "syncing": self.syncing,
                "last_sync": snapshot.get("synced_at") if snapshot else None,
                "last_sync_error": self.last_sync_error,
                "watcher": self.watcher_mode,
                "source": get_settings()[0]["source"],
                "library_count": len(snapshot["libraries"]) if snapshot else 0,
                "item_count": len(snapshot["items"]) if snapshot else 0,
                "last_cleanup": (datetime.fromtimestamp(self.last_cleanup, timezone.utc)
                                 .isoformat(timespec="seconds") if self.last_cleanup else None),
                "last_cleanup_result": self.last_cleanup_result,
                "activity_latest": activity.latest_ts(),
            }

    def _item_match_keys(self, library_id):
        """All candidate asset folder names for a library's items (NFC)."""
        keys = set()
        for it in self.snapshot["items"].values():
            if it["library_id"] != library_id:
                continue
            for folder in it.get("folders", []):
                keys.add(assets_mod.nfc(folder))
            if it.get("year"):
                keys.add(assets_mod.nfc(f"{it['title']} ({it['year']})"))
            keys.add(assets_mod.nfc(it["title"]))
        return keys

    def _compute_libmap(self):
        """Map each Plex library to an asset library dir.

        Name-based first (exact -> case-insensitive -> sanitized -> same words in
        any order, "Movies: French" = "french movies"). Libraries still
        unmatched (e.g. Plex "TV: Anime" vs asset dir "anime") fall back to content
        overlap: the dir containing the most of the library's item folders wins.
        Multiple libraries may share one dir.

        Every top-level dir is considered, selected or not. A library whose
        home is an unselected dir maps there and is then ignored (see
        _lib_assets) rather than being attached to the selected dir that
        happens to share some titles ("Movies: French" belongs in "french
        movies", not "Movies").
        """
        mapping = {}
        libs = self.snapshot["libraries"] if self.snapshot else []
        dirs = self.all_dirs or {k: set(v) for k, v in self.asset_index.items()}
        lower = {k.lower(): k for k in dirs}
        sanitized_dirs = {assets_mod.sanitize_name(k): k for k in dirs}
        worded_dirs = {}
        for k in dirs:
            worded_dirs.setdefault(_words(k), k)
        unmatched = []
        for lib in libs:
            title = assets_mod.nfc(lib["title"])
            key = None
            if title in dirs:
                key = title
            elif title.lower() in lower:
                key = lower[title.lower()]
            elif assets_mod.sanitize_name(title) in sanitized_dirs:
                key = sanitized_dirs[assets_mod.sanitize_name(title)]
            elif _words(title) and _words(title) in worded_dirs:
                # "Movies: French" -> "french movies": same words, any order.
                # Decided by name, so an empty home dir can't lose its library
                # to a dir that merely shares some titles.
                key = worded_dirs[_words(title)]
            mapping[lib["id"]] = key
            if key is None:
                unmatched.append(lib)
        # A dir a library owns by name is not up for grabs by content: with
        # "french movies" gone, "Movies: French" shares many titles with
        # "Movies" but must not be attached to it (its titles' folders would
        # be created there and kept as placeholders). Unclaimed dirs, like
        # "anime" for "TV: Anime" and "TV: Animated Shows", can be shared.
        claimed = {k for k in mapping.values() if k is not None}
        for lib in unmatched:
            keys = self._item_match_keys(lib["id"])
            best, best_score = None, 0
            for dir_key, folders in dirs.items():
                if dir_key in claimed:
                    continue
                score = len(keys & set(folders))
                if score > best_score:
                    best, best_score = dir_key, score
            if best and best_score >= max(3, len(keys) // 20):
                mapping[lib["id"]] = best
                log.info('Library "%s" mapped to assets dir "%s" by content overlap '
                         "(%d matching folders)", lib["title"], best, best_score)
        return mapping

    def _lib_assets(self, lib):
        """(lib_index, sanitized_map, found) for a Plex library dict."""
        if self._libmap_version != self.data_version:
            self._libmap = self._compute_libmap()
            self._libmap_version = self.data_version
        key = self._libmap.get(lib["id"])
        if key is None or key not in self.asset_index:
            return {}, {}, False  # no asset folder, or its folder is not selected
        return self.asset_index[key], self._sanitized.get(key, {}), True

    def sidebar(self):
        with self._lock:
            if not self.snapshot:
                return []
            out = []
            configured = self.asset_folders is not None
            collections_by_lib = {}
            for coll in self.snapshot["collections"].values():
                collections_by_lib.setdefault(coll["library_id"], []).append(coll)
            for lib in self.snapshot["libraries"]:
                lib_index, sanitized, found = self._lib_assets(lib)
                lib_key = self._lib_key(lib)
                if configured and not found:
                    continue  # library has no selected asset folder -> hidden
                colls = []
                for coll in sorted(collections_by_lib.get(lib["id"], []),
                                   key=lambda c: c["title"].lower()):
                    # Only the folder Kometa reads counts (see kometa_folder_name).
                    entry = lib_index.get(assets_mod.kometa_folder_name(coll["title"]))
                    poster_rel = entry["poster"] if entry else None
                    colls.append({
                        "id": coll["id"],
                        "title": coll["title"],
                        "child_count": len(coll["children"]),
                        "poster": bool(poster_rel),
                        "thumb": (f"/assets/api/thumb?rel={quote(poster_rel)}"
                                  f"&v={entry.get('poster_mtime', 0)}") if poster_rel else None,
                        "search": self._search(coll["title"], None, "collections",
                                               lib_key, entry,
                                               assets_mod.kometa_folder_name(coll["title"])),
                    })
                item_count = sum(1 for it in self.snapshot["items"].values()
                                 if it["library_id"] == lib["id"])
                out.append({
                    "id": lib["id"],
                    "title": lib["title"],
                    "type": lib["type"],
                    "item_count": item_count,
                    "assets_dir_found": found,
                    "collections": colls,
                })
            return out

    def _lib_key(self, lib):
        """Selected asset dir a Plex library maps to, else None (call after
        _lib_assets)."""
        key = self._libmap.get(lib["id"]) if lib else None
        return key if key in self.asset_index else None

    @staticmethod
    def _search(title, year, section, lib_key, entry, fallback_folder):
        """What assetory needs to search for a missing poster and save it
        into the right folder: the existing asset folder when there is one,
        otherwise the folder Kometa would look for (the media folder name)."""
        folder = (entry or {}).get("folder") or fallback_folder
        out = {"term": title, "section": section, "year": str(year or "")}
        if lib_key and folder:
            out.update({"into": folder, "lib": lib_key})
        return out

    @staticmethod
    def _fallback_folder(item):
        if item.get("folders"):
            return item["folders"][0]
        return f"{item['title']} ({item['year']})" if item.get("year") else item["title"]

    @staticmethod
    def _candidates(item):
        candidates = list(item.get("folders", []))
        if item.get("year"):
            candidates.append(f"{item['title']} ({item['year']})")
        candidates.append(item["title"])
        return candidates

    def _item_payload(self, item, lib_index, sanitized, lib_key=None):
        title, year = item["title"], item.get("year")
        entry = assets_mod.find_entry(lib_index, sanitized, self._candidates(item))

        poster_rel = entry["poster"] if entry else None
        thumb = None
        if poster_rel:
            thumb = f"/assets/api/thumb?rel={quote(poster_rel)}&v={entry.get('poster_mtime', 0)}"
        payload = {
            "ratingKey": item["ratingKey"],
            "title": title,
            "year": year,
            "type": item["type"],
            "poster": bool(poster_rel),
            "thumb": thumb,
            "seasons": None,
            "search": self._search(title, year,
                                   "shows" if item["type"] == "show" else "movies",
                                   lib_key, entry, self._fallback_folder(item)),
        }
        if item["type"] == "show":
            authoritative = set(item.get("seasons", []))
            have = set(entry["seasons"].keys()) if entry else set()
            payload["seasons"] = {
                "present": len(authoritative & {int(k) for k in have}),
                "total": len(authoritative),
            }
        return payload

    def library_items(self, library_id):
        with self._lock:
            if not self.snapshot:
                return None
            lib = next((l for l in self.snapshot["libraries"] if l["id"] == library_id), None)
            if lib is None:
                return None
            lib_index, sanitized, _ = self._lib_assets(lib)
            lib_key = self._lib_key(lib)
            return [self._item_payload(it, lib_index, sanitized, lib_key)
                    for it in self.snapshot["items"].values()
                    if it["library_id"] == library_id]

    def item_seasons(self, rating_key):
        """Season-by-season asset detail for one show (Season 0 labeled Specials)."""
        with self._lock:
            if not self.snapshot:
                return None
            item = self.snapshot["items"].get(str(rating_key))
            if item is None or item["type"] != "show":
                return None
            lib = next((l for l in self.snapshot["libraries"]
                        if l["id"] == item["library_id"]), None)
            lib_index, sanitized, _ = self._lib_assets(lib) if lib else ({}, {}, False)
            entry = assets_mod.find_entry(lib_index, sanitized, self._candidates(item))
            search = self._search(item["title"], item.get("year"), "shows",
                                  self._lib_key(lib), entry, self._fallback_folder(item))
            asset_seasons = entry["seasons"] if entry else {}
            seasons_mtime = entry.get("seasons_mtime", {}) if entry else {}
            seasons = []
            for n in sorted(set(item.get("seasons", []))):
                rel = asset_seasons.get(n)
                seasons.append({
                    "season": n,
                    "label": "Specials" if n == 0 else f"Season {n}",
                    "present": rel is not None,
                    "thumb": (f"/assets/api/thumb?rel={quote(rel)}"
                              f"&v={seasons_mtime.get(n, 0)}") if rel else None,
                })
            poster_rel = entry["poster"] if entry else None
            return {
                "ratingKey": item["ratingKey"],
                "title": item["title"],
                "year": item.get("year"),
                "poster": bool(poster_rel),
                "thumb": (f"/assets/api/thumb?rel={quote(poster_rel)}"
                          f"&v={entry.get('poster_mtime', 0)}") if poster_rel else None,
                "seasons": seasons,
                "search": search,
            }

    def collection_items(self, collection_id):
        with self._lock:
            if not self.snapshot:
                return None
            coll = self.snapshot["collections"].get(collection_id)
            if coll is None:
                return None
            lib = next((l for l in self.snapshot["libraries"]
                        if l["id"] == coll["library_id"]), None)
            lib_index, sanitized, _ = self._lib_assets(lib) if lib else ({}, {}, False)
            lib_key = self._lib_key(lib)
            out = []
            for rk in coll["children"]:
                item = self.snapshot["items"].get(rk)
                if item:
                    out.append(self._item_payload(item, lib_index, sanitized, lib_key))
            return out


STATE = AppState()
