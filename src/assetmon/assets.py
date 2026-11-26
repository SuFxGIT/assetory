"""Read-only scanner for the Kometa assets directory.

Layout (Kometa asset_folders: true, organized per library):
    <assets_dir>/<Library Name>/<Item Folder>/poster.{jpg,jpeg,png,webp}
    <assets_dir>/<Library Name>/<Show Folder>/SeasonNN.{jpg,jpeg,png,webp}   (Season00 = Specials)

This module NEVER writes to the assets directory.
"""

import os
import re
import unicodedata

POSTER_EXT_PRIORITY = ("jpg", "jpeg", "png", "webp")
SEASON_RE = re.compile(r"^season(\d+)\.(jpg|jpeg|png|webp)$", re.IGNORECASE)
POSTER_RE = re.compile(r"^poster\.(jpg|jpeg|png|webp)$", re.IGNORECASE)

# Characters Kometa/filesystems strip or replace in asset folder names.
_SANITIZE_RE = re.compile(r'[\\/:*?"<>|]')


def nfc(s):
    return unicodedata.normalize("NFC", s)


def sanitize_name(name):
    """Filesystem-safe view of a title, for fallback matching."""
    return re.sub(r"\s+", " ", _SANITIZE_RE.sub("", nfc(name))).strip().lower()


# Characters Kometa (pathvalidate) drops from a collection name to get its
# asset folder name.
_KOMETA_INVALID_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def kometa_folder_name(name):
    """The asset folder Kometa reads for a collection called ``name``.

    Kometa makes the name a valid folder name first: characters like ``:``
    and ``?`` are removed and trailing dots and spaces stripped. Its own log
    shows it ("Log Folder Name: Mission: Impossible is invalid using Mission
    Impossible"). So "Before..." is read from "Before", "Monsters, Inc."
    from "Monsters, Inc", "Spider-Man: Spider-Verse" from "Spider-Man
    Spider-Verse". A folder named exactly like the collection is ignored.
    """
    return _KOMETA_INVALID_RE.sub("", nfc(name)).strip().rstrip(" .")


def loose_name(name):
    """Punctuation-insensitive view of a name, for last-resort matching.

    Collapses everything that isn't a letter or digit, so "Man vs. Baby (2025)"
    and "Man Vs Baby (2025)" both become "man vs baby 2025".
    """
    return re.sub(r"[\W_]+", " ", nfc(name).lower()).strip()


def _ext_rank(filename):
    ext = filename.rsplit(".", 1)[-1].lower()
    return POSTER_EXT_PRIORITY.index(ext) if ext in POSTER_EXT_PRIORITY else 99


def _scan_item_folder(path):
    """Return {"poster": name|None, "poster_mtime": int,
               "seasons": {int: name}, "seasons_mtime": {int: int}}.

    mtimes are tracked so an in-place file replacement (Kometa rewrites the same
    filename) still changes the index and busts thumbnail caches.
    """
    poster_by_ext = {}
    seasons = {}
    seasons_mtime = {}
    try:
        with os.scandir(path) as it:
            for entry in it:
                if not entry.is_file():
                    continue
                m = POSTER_RE.match(entry.name)
                if m:
                    poster_by_ext[m.group(1).lower()] = entry.name
                    continue
                m = SEASON_RE.match(entry.name)
                if m:
                    num = int(m.group(1))
                    # Deterministic pick if duplicates with different extensions exist
                    if num not in seasons or _ext_rank(entry.name) < _ext_rank(seasons[num]):
                        seasons[num] = entry.name
                        try:
                            seasons_mtime[num] = int(entry.stat().st_mtime)
                        except OSError:
                            seasons_mtime[num] = 0
    except OSError:
        return {"poster": None, "poster_mtime": 0, "seasons": {}, "seasons_mtime": {}}
    poster, mtime = None, 0
    for ext in POSTER_EXT_PRIORITY:
        if ext in poster_by_ext:
            poster = poster_by_ext[ext]
            try:
                mtime = int(os.stat(os.path.join(path, poster)).st_mtime)
            except OSError:
                mtime = 0
            break
    return {"poster": poster, "poster_mtime": mtime,
            "seasons": seasons, "seasons_mtime": seasons_mtime}


def scan_assets(assets_dir, include=None):
    """Full scan.

    `include`: set of top-level directory names (NFC) to scan, or None for all.

    Returns {library_dir_name(NFC): {folder_name(NFC): {
        "poster": rel_path|None, "poster_mtime": int, "seasons": {int: rel_path}}}}
    rel_path values are relative to assets_dir (used by the thumbnail endpoint).
    """
    index = {}
    if not assets_dir or not os.path.isdir(assets_dir):
        return index
    try:
        lib_entries = sorted(os.scandir(assets_dir), key=lambda e: e.name)
    except OSError:
        return index
    for lib in lib_entries:
        if not lib.is_dir() or lib.name.startswith("."):
            continue
        if include is not None and nfc(lib.name) not in include:
            continue
        lib_index = {}
        try:
            item_entries = os.scandir(lib.path)
        except OSError:
            continue
        with item_entries:
            for item in item_entries:
                if not item.is_dir() or item.name.startswith("."):
                    continue
                data = _scan_item_folder(item.path)
                rel_base = f"{lib.name}/{item.name}"
                lib_index[nfc(item.name)] = {
                    "folder": nfc(item.name),
                    "poster": f"{rel_base}/{data['poster']}" if data["poster"] else None,
                    "poster_mtime": data["poster_mtime"],
                    "seasons": {n: f"{rel_base}/{f}" for n, f in data["seasons"].items()},
                    "seasons_mtime": data["seasons_mtime"],
                }
        index[nfc(lib.name)] = lib_index
    return index


def list_dir_names(assets_dir):
    """{top-level dir: set(child folder names)} for EVERY top-level folder,
    selected or not. Names only, no per-item scan, so it stays cheap. Used to
    find which asset folder a Plex library belongs to, so a library whose
    home is an unselected folder is not attached to a selected one instead.
    """
    out = {}
    if not assets_dir or not os.path.isdir(assets_dir):
        return out
    try:
        tops = [e for e in os.scandir(assets_dir) if e.is_dir() and not e.name.startswith(".")]
    except OSError:
        return out
    for top in tops:
        try:
            with os.scandir(top.path) as it:
                out[nfc(top.name)] = {nfc(e.name) for e in it
                                      if e.is_dir() and not e.name.startswith(".")}
        except OSError:
            out[nfc(top.name)] = set()
    return out


def list_library_dirs(assets_dir):
    """Top-level non-hidden directories of assets_dir with their subfolder counts.

    Returns [{"name": nfc(name), "folders": int}] sorted case-insensitively;
    [] if the directory is missing or unreadable. Cheap: no per-item scanning.
    """
    out = []
    if not assets_dir or not os.path.isdir(assets_dir):
        return out
    try:
        entries = list(os.scandir(assets_dir))
    except OSError:
        return out
    for entry in entries:
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        count = 0
        try:
            with os.scandir(entry.path) as it:
                count = sum(1 for e in it if e.is_dir() and not e.name.startswith("."))
        except OSError:
            pass
        out.append({"name": nfc(entry.name), "folders": count})
    out.sort(key=lambda d: d["name"].lower())
    return out


def build_match_maps(lib_index):
    """Precomputed fallback lookup maps for one library's index."""
    return {
        "sanitized": {sanitize_name(name): entry for name, entry in lib_index.items()},
        "loose": {loose_name(name): entry for name, entry in lib_index.items()},
    }


def find_entry(lib_index, match_maps, candidates):
    """Best matching asset entry for an ordered list of candidate folder names.

    Match tiers: exact (NFC) -> sanitized -> punctuation-insensitive. Prefers the
    first match that actually contains assets — Kometa setups can have an empty
    "Title (Year)" folder next to a populated "Title" folder.
    """
    if not lib_index:
        return None
    first = None
    for lookup in (lambda c: lib_index.get(nfc(c)),
                   lambda c: match_maps["sanitized"].get(sanitize_name(c)),
                   lambda c: match_maps["loose"].get(loose_name(c))):
        for cand in candidates:
            if not cand:
                continue
            entry = lookup(cand)
            if entry is None:
                continue
            if entry["poster"] or entry["seasons"]:
                return entry
            if first is None:
                first = entry
    return first
