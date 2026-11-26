"""On-demand poster thumbnails, cached under /config/cache/thumbs (never in /assets)."""

import hashlib
import logging
import os
import threading

from PIL import Image

from .config import CONFIG_DIR

log = logging.getLogger("asset-monitor.thumbs")

THUMB_DIR = os.path.join(CONFIG_DIR, "cache", "thumbs")
THUMB_HEIGHT = 240  # 2x for crisp rendering at ~120px display height
_semaphore = threading.Semaphore(4)


def resolve_asset(assets_dir, rel):
    """Resolve a client-supplied relative path strictly inside assets_dir, or None."""
    if not assets_dir or not rel:
        return None
    base = os.path.realpath(assets_dir)
    target = os.path.realpath(os.path.join(base, rel))
    if target != base and not target.startswith(base + os.sep):
        return None
    return target if os.path.isfile(target) else None


def _cache_key(rel, st):
    return hashlib.sha1(
        f"{rel}|{int(st.st_mtime)}|{st.st_size}|{THUMB_HEIGHT}".encode()).hexdigest()


def cache_stats():
    """(files, bytes) currently in the thumbnail cache."""
    files = size = 0
    try:
        with os.scandir(THUMB_DIR) as it:
            for e in it:
                if e.is_file():
                    files += 1
                    size += e.stat().st_size
    except OSError:
        pass
    return files, size


def cleanup(assets_dir, rels):
    """Delete cached thumbnails that no current poster would use.

    A thumbnail's name is a hash of the poster's path, mtime and size, so a
    replaced poster leaves its old thumbnail behind. ``rels`` is every poster
    path the Libraries view can show right now; anything else in the cache
    is stale. Returns (files removed, bytes freed).
    """
    wanted = set()
    base = os.path.realpath(assets_dir) if assets_dir else ""
    for rel in rels:
        try:
            st = os.stat(os.path.join(base, rel))
        except OSError:
            continue
        wanted.add(f"{_cache_key(rel, st)}.webp")
    removed = freed = 0
    try:
        entries = list(os.scandir(THUMB_DIR))
    except OSError:
        return 0, 0
    for e in entries:
        if not e.is_file() or e.name in wanted:
            continue
        try:
            size = e.stat().st_size
            os.unlink(e.path)
            removed += 1
            freed += size
        except OSError:
            pass
    if removed:
        log.info("Thumbnail cleanup: removed %d stale files (%.1f MB)", removed, freed / 1_048_576)
    return removed, freed


def get_thumb(assets_dir, rel):
    """Path to a cached thumbnail for the asset at rel, generating it if needed."""
    source = resolve_asset(assets_dir, rel)
    if source is None:
        return None
    try:
        st = os.stat(source)
    except OSError:
        return None
    key = _cache_key(rel, st)
    cached = os.path.join(THUMB_DIR, f"{key}.webp")
    if os.path.isfile(cached):
        return cached
    with _semaphore:
        if os.path.isfile(cached):
            return cached
        try:
            os.makedirs(THUMB_DIR, exist_ok=True)
            with Image.open(source) as img:
                img = img.convert("RGB")
                ratio = THUMB_HEIGHT / img.height
                img = img.resize((max(1, round(img.width * ratio)), THUMB_HEIGHT),
                                 Image.LANCZOS)
                tmp = cached + ".tmp"
                img.save(tmp, "WEBP", quality=80)
                os.replace(tmp, cached)
            return cached
        except (OSError, ValueError) as e:
            log.warning("Thumbnail failed for %s: %s", rel, e)
            return None
