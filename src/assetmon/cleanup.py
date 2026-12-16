"""Asset folder cleanup: find folders nothing uses, move them to a trash,
restore them, purge the trash.

Kometa only ever reads the asset folder, so folders for titles that left
Plex, and empty folders, stay forever unless something removes them.

Candidates (recomputed on every request, never trusted from the client):

- empty      a title folder with nothing in it that no Plex title uses;
             "duplicate of X" when a
             sibling with the same title holds the posters. Empty folders
             named after a Plex title are placeholders, like the ones Kometa's
             create_asset_folders makes, and are kept, unless they only
             look like the folder Plex uses ("Howl's Moving Castle (2004)"
             next to a populated "Howls Moving Castle (2004)").
- duplicate  a folder with images that is the same title as the folder Plex
             uses, spelled differently ("Thunderbolts* (2025)" next to
             "Thunderbolts (2025)", "FROM (2022)" next to "From (2022)"):
             Kometa only reads Plex's, so its posters are never used
- not-in-plex    a folder with images that no Plex title or collection
             matches, and whose name carries a year
- unmatched  the same without a year: often Kometa collection art for a
             collection Plex does not have yet, so it is never preselected
- misplaced  posters in a folder Kometa does not read, while the folder it
             does read is empty or missing. Titles: an empty folder named after
             Plex's media folder next to a same-title sibling holding the
             posters ("A Little Princess Sara (1985)" vs "A Little Princess
             Sara"). Collections: the poster sits under the collection's raw
             name ("Mission: Impossible") but Kometa reads the folder-safe
             name ("Mission Impossible"). Merging moves the posters into the
             folder Kometa reads (creating it if needed) and removes the
             emptied one.

Nothing is deleted outright. A folder moves to
``<trash>/<YYYY-MM-DD_HHMMSS>/<library>/<folder>`` — the same layout the
"Cleanup Assets" user script uses, so both share one trash — and can be
moved back. Batches older than the retention are purged. The trash must sit
outside the asset folder: Kometa searches asset_depth levels deep and would
still read posters inside it.
"""

import logging
import os
import re
import shutil
import time
from datetime import datetime

from . import assets as assets_mod

log = logging.getLogger("asset-monitor.cleanup")

TRASH_DIR = os.environ.get("TRASH_DIR", "/trash")
RETENTION_DAYS = int(os.environ.get("TRASH_DAYS", "30"))
BATCH_FMT = "%Y-%m-%d_%H%M%S"
_YEAR_RE = re.compile(r"\((19|20)\d{2}\)")
_IMAGE_RE = re.compile(r"\.(jpe?g|png|webp)$", re.IGNORECASE)


class CleanupError(Exception):
    pass


def trash_available():
    return os.path.isdir(TRASH_DIR) and os.access(TRASH_DIR, os.W_OK)


def _and(name):
    """"&" reads as "and": "Love, Death & Robots" is the same title as the
    media folder "Love Death and Robots (2019)"."""
    return name.replace("&", " and ")


def _one_year(name):
    """"Alice in Borderland 2020 (2020)" -> "Alice in Borderland (2020)": the
    media folder repeats the year, the asset folder often doesn't."""
    return re.sub(r"\s+((?:19|20)\d{2})\s*\(\1\)\s*$", r" (\1)", name)


def _base_title(name):
    """"Ajin (2016)" and "Ajin" -> "ajin", for spotting duplicates."""
    return assets_mod.loose_name(_and(re.sub(r"\s*\((19|20)\d{2}\)\s*$", "", _one_year(name))))


def _compact(name):
    """"Howl's Moving Castle (2004)" and "Howls Moving Castle (2004)" ->
    "howlsmovingcastle2004": letters and digits only, year kept."""
    return re.sub(r"[\W_]+", "", _and(_one_year(assets_mod.nfc(name))).lower())


def _folder_stats(path):
    files = size = 0
    images = []
    for root, _dirs, names in os.walk(path):
        for n in names:
            files += 1
            try:
                size += os.path.getsize(os.path.join(root, n))
            except OSError:
                pass
            if _IMAGE_RE.search(n) and root == path:
                images.append(n)
    return files, size, sorted(images)


def find_candidates(assets_dir, asset_index, used, plex_names=None, collection_folders=None):
    """Folders nothing uses.

    ``asset_index``: the Libraries scan ({lib: {folder: entry}}), only for
    the folders selected in Settings, which are the only ones looked at.
    ``used``: {lib: set(folder)} that some Plex title or collection matches.
    ``plex_names``: {lib: set(folder)} named exactly like a Plex media
    folder.
    """
    plex_names = plex_names or {}
    collection_folders = collection_folders or {}
    out = []
    if not assets_dir or not os.path.isdir(assets_dir):
        return out
    try:
        libs = sorted((e for e in os.scandir(assets_dir)
                       if e.is_dir() and not e.name.startswith(".")),
                      key=lambda e: e.name.lower())
    except OSError:
        return out
    for lib in libs:
        lib_name = assets_mod.nfc(lib.name)
        scanned = lib_name in asset_index
        if not scanned:
            continue  # only the folders ticked in Settings → Choose folders
        try:
            folders = sorted((e for e in os.scandir(lib.path)
                              if e.is_dir() and not e.name.startswith(".")),
                             key=lambda e: e.name.lower())
        except OSError:
            continue
        populated = {}
        populated_same = {}   # compact full name (year kept) -> populated folder
        for f in folders:
            try:
                if any(True for _ in os.scandir(f.path)):
                    populated.setdefault(_base_title(f.name), f.name)
                    populated_same.setdefault(_compact(f.name), f.name)
            except OSError:
                pass
        lib_used = used.get(lib_name, set())
        lib_plex = plex_names.get(lib_name, set())
        plex_same = {_compact(f.name): f.name for f in folders
                     if assets_mod.nfc(f.name) in lib_plex}
        # A collection's folder shares its name with the films in it ("Batman"
        # and "Batman (1989)"): it holds collection art, never a title's
        # misplaced posters.
        lib_colls = collection_folders.get(lib_name, {})   # {Kometa folder: title}
        # Empty Plex-named folders whose posters sit in a sibling: merge.
        merges = {}
        for f in folders:
            name = assets_mod.nfc(f.name)
            twin = populated.get(_base_title(f.name))
            if (scanned and name in lib_plex and twin and twin != f.name
                    and assets_mod.nfc(twin) not in lib_plex
                    and assets_mod.nfc(twin) not in lib_colls):
                try:
                    if not any(True for _ in os.scandir(f.path)):
                        merges[name] = assets_mod.nfc(twin)
                except OSError:
                    pass
        # Collections: posters under a look-alike name of the folder Kometa reads.
        coll_merges = []
        names_here = {assets_mod.nfc(f.name): f for f in folders}
        for kfolder, title in sorted(lib_colls.items()):
            kpath = names_here.get(kfolder)
            try:
                if kpath is not None and any(True for _ in os.scandir(kpath.path)):
                    continue  # Kometa's folder already has the art
            except OSError:
                continue
            for name, f in names_here.items():
                if (name != kfolder and assets_mod.loose_name(name) == assets_mod.loose_name(kfolder)
                        and name not in lib_plex and name not in lib_colls):
                    files, size, images = _folder_stats(f.path)
                    if not images:
                        continue
                    poster = next((i for i in images if i.lower().startswith("poster.")), images[0])
                    coll_merges.append({
                        "lib": lib_name, "folder": kfolder, "reason": "misplaced", "merge_from": name,
                        "files": files, "bytes": size, "poster": f"{lib.name}/{f.name}/{poster}",
                        "detail": f"Kometa reads “{kfolder}” for the collection “{title}”; "
                                  f"its poster is in “{name}”"})
                    break
        out.extend(coll_merges)
        merged_from = set(merges.values()) | {m["merge_from"] for m in coll_merges}
        handled = {m["folder"] for m in coll_merges}
        for f in folders:
            name = assets_mod.nfc(f.name)
            try:
                empty = not any(True for _ in os.scandir(f.path))
            except OSError:
                continue
            item = {"lib": lib_name, "folder": name, "files": 0, "bytes": 0,
                    "poster": None, "detail": ""}
            if name in merges:
                src = merges[name]
                files, size, images = _folder_stats(os.path.join(lib.path, src))
                poster = next((i for i in images if i.lower().startswith("poster.")),
                              images[0] if images else None)
                item.update(reason="misplaced", merge_from=src, files=files, bytes=size,
                            poster=f"{lib.name}/{src}/{poster}" if poster else None,
                            detail=f"Plex uses this folder; its posters are in “{src}”")
                out.append(item)
                continue
            if name in merged_from or name in handled:
                continue  # part of a merge offered above
            if empty and scanned and (name in lib_plex or name in lib_used):
                # A look-alike of the folder Plex really uses, which already
                # holds the posters ("Howl's Moving Castle (2004)" next to
                # "Howls Moving Castle (2004)"): a leftover, not a placeholder.
                same = populated_same.get(_compact(name))
                if not (same and same != f.name and name not in lib_plex
                        and name not in lib_colls and assets_mod.nfc(same) in lib_plex):
                    continue  # a placeholder for a Plex title, as Kometa makes them
                item["reason"] = "empty"
                item["detail"] = f"duplicate of {same}, the folder Plex uses"
                out.append(item)
                continue
            if empty:
                twin = populated.get(_base_title(name))
                item["reason"] = "empty"
                if twin and twin != f.name:
                    item["detail"] = f"duplicate of {twin}"
                out.append(item)
                continue
            if not scanned:
                continue
            same = populated_same.get(_compact(name))
            if (same is None or same == f.name) and _compact(name) in plex_same:
                same = plex_same[_compact(name)]
            if (same and same != f.name and assets_mod.nfc(same) in lib_plex
                    and name not in lib_plex and name not in lib_colls):
                files, size, images = _folder_stats(f.path)
                if images:
                    poster = next((i for i in images if i.lower().startswith("poster.")), images[0])
                    item.update(reason="duplicate", files=files, bytes=size,
                                poster=f"{lib.name}/{f.name}/{poster}",
                                detail=f"same title as {same}, the folder Plex uses")
                    out.append(item)
                    continue
            if name in lib_used:
                continue
            files, size, images = _folder_stats(f.path)
            if not images:
                continue  # no posters in it: leave non-image content alone
            poster = next((i for i in images if i.lower().startswith("poster.")), images[0])
            item.update(files=files, bytes=size, poster=f"{lib.name}/{f.name}/{poster}")
            if _YEAR_RE.search(name):
                item["reason"] = "not-in-plex"
                item["detail"] = "no Plex title matches it"
            else:
                item["reason"] = "unmatched"
                item["detail"] = "may be Kometa collection art"
            out.append(item)
    return out


def _safe_name(name):
    name = (name or "").strip()
    if not name or name in (".", "..") or name.startswith(".") or any(c in name for c in "/\\\x00"):
        raise CleanupError(f"Bad folder name: {name!r}")
    return name


def move_to_trash(assets_dir, items, allowed):
    """Move ``items`` ([{lib, folder}]) into a new trash batch.

    Only pairs present in ``allowed`` (the current candidates) are touched,
    so the endpoint cannot be pointed at an arbitrary folder.
    """
    if not trash_available():
        raise CleanupError(f"Trash folder {TRASH_DIR} is not mounted or not writable")
    allowed = {(c["lib"], c["folder"]) for c in allowed}
    batch = os.path.join(TRASH_DIR, time.strftime(BATCH_FMT))
    moved, failed = [], []
    for it in items:
        try:
            lib, folder = _safe_name(it.get("lib")), _safe_name(it.get("folder"))
        except CleanupError as e:
            failed.append({"item": it, "error": str(e)})
            continue
        if (lib, folder) not in allowed:
            failed.append({"item": it, "error": "not a cleanup candidate (any more)"})
            continue
        src = os.path.join(assets_dir, lib, folder)
        dst_dir = os.path.join(batch, lib)
        try:
            os.makedirs(dst_dir, exist_ok=True)
            shutil.move(src, os.path.join(dst_dir, folder))
            moved.append({"batch": os.path.basename(batch), "lib": lib, "folder": folder})
        except OSError as e:
            failed.append({"item": it, "error": str(e)})
    if moved:
        log.info("Moved %d asset folders to %s", len(moved), batch)
    return moved, failed


def merge(assets_dir, items, allowed):
    """Move the posters of each misplaced folder's sibling into it.

    Only current "misplaced" candidates are accepted, and only into a folder
    that is still empty, so nothing is ever overwritten. The emptied sibling
    is removed.
    """
    allowed = {(c["lib"], c["folder"]): c["merge_from"] for c in allowed
               if c.get("reason") == "misplaced"}
    merged, failed = [], []
    for it in items:
        try:
            lib, folder = _safe_name(it.get("lib")), _safe_name(it.get("folder"))
        except CleanupError as e:
            failed.append({"item": it, "error": str(e)})
            continue
        src_name = allowed.get((lib, folder))
        if not src_name:
            failed.append({"item": it, "error": "not a merge candidate (any more)"})
            continue
        dst = os.path.join(assets_dir, lib, folder)
        src = os.path.join(assets_dir, lib, src_name)
        try:
            if not os.path.exists(dst):
                os.rename(src, dst)  # the folder Kometa reads does not exist yet
                merged.append({"lib": lib, "folder": folder, "from": src_name})
                continue
            if any(True for _ in os.scandir(dst)):
                failed.append({"item": it, "error": "the target folder is no longer empty"})
                continue
            for entry in list(os.scandir(src)):
                shutil.move(entry.path, os.path.join(dst, entry.name))
            os.rmdir(src)
            merged.append({"lib": lib, "folder": folder, "from": src_name})
        except OSError as e:
            failed.append({"item": it, "error": str(e)})
    if merged:
        log.info("Merged %d misplaced asset folders", len(merged))
    return merged, failed


def list_trash():
    """Everything in the trash, newest batch first."""
    out = []
    if not os.path.isdir(TRASH_DIR):
        return out
    try:
        batches = sorted((e for e in os.scandir(TRASH_DIR) if e.is_dir()),
                         key=lambda e: e.name, reverse=True)
    except OSError:
        return out
    for b in batches:
        try:
            when = datetime.strptime(b.name, BATCH_FMT)
        except ValueError:
            when = datetime.fromtimestamp(b.stat().st_mtime)
        expires = when.timestamp() + RETENTION_DAYS * 86400
        try:
            libs = [e for e in os.scandir(b.path) if e.is_dir()]
        except OSError:
            continue
        for lib in libs:
            for f in sorted(os.scandir(lib.path), key=lambda e: e.name.lower()):
                if not f.is_dir():
                    continue
                files, size, _ = _folder_stats(f.path)
                out.append({"batch": b.name, "lib": assets_mod.nfc(lib.name),
                            "folder": assets_mod.nfc(f.name), "files": files, "bytes": size,
                            "deleted_at": when.isoformat(timespec="seconds"),
                            "expires_at": datetime.fromtimestamp(expires).isoformat(timespec="seconds")})
    return out


def _trash_path(batch, lib, folder):
    batch = _safe_name(batch)
    return os.path.join(TRASH_DIR, batch, _safe_name(lib), _safe_name(folder))


def restore(assets_dir, items):
    """Move trashed folders back. Refuses to overwrite a folder that exists."""
    restored, failed = [], []
    for it in items:
        try:
            src = _trash_path(it.get("batch"), it.get("lib"), it.get("folder"))
            dst = os.path.join(assets_dir, _safe_name(it.get("lib")), _safe_name(it.get("folder")))
        except CleanupError as e:
            failed.append({"item": it, "error": str(e)})
            continue
        if not os.path.isdir(src):
            failed.append({"item": it, "error": "not in the trash"})
            continue
        if os.path.exists(dst):
            failed.append({"item": it, "error": "a folder with that name exists again"})
            continue
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            restored.append({"lib": it["lib"], "folder": it["folder"]})
            _prune_empty_parents(os.path.dirname(src))
        except OSError as e:
            failed.append({"item": it, "error": str(e)})
    return restored, failed


def delete_forever(items):
    removed = 0
    for it in items:
        try:
            path = _trash_path(it.get("batch"), it.get("lib"), it.get("folder"))
        except CleanupError:
            continue
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
            removed += 1
            _prune_empty_parents(os.path.dirname(path))
    return removed


def purge_expired():
    """Remove trash batches older than the retention. Returns their names."""
    if not os.path.isdir(TRASH_DIR):
        return 0
    cutoff = time.time() - RETENTION_DAYS * 86400
    removed = []
    for b in os.scandir(TRASH_DIR):
        if not b.is_dir():
            continue
        try:
            when = datetime.strptime(b.name, BATCH_FMT).timestamp()
        except ValueError:
            when = b.stat().st_mtime
        if when < cutoff:
            shutil.rmtree(b.path, ignore_errors=True)
            removed.append(b.name)
    if removed:
        log.info("Purged %d trash batches older than %d days", len(removed), RETENTION_DAYS)
    return removed


def _prune_empty_parents(path):
    """Drop now-empty <batch>/<lib> and <batch> folders."""
    for p in (path, os.path.dirname(path)):
        if os.path.abspath(p) == os.path.abspath(TRASH_DIR):
            return
        try:
            os.rmdir(p)
        except OSError:
            return
