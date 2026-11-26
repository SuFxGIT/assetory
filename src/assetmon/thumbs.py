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


def get_thumb(assets_dir, rel):
    """Path to a cached thumbnail for the asset at rel, generating it if needed."""
    source = resolve_asset(assets_dir, rel)
    if source is None:
        return None
    try:
        st = os.stat(source)
    except OSError:
        return None
    key = hashlib.sha1(f"{rel}|{int(st.st_mtime)}|{st.st_size}|{THUMB_HEIGHT}".encode()).hexdigest()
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
