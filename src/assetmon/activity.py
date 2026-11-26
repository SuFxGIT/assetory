"""Activity log: what Assetory did, and to which folders.

Every action that changes the asset folder, or that runs on its own in
the background, is recorded here: posters saved, folders created, cleanup
moves, merges, restores and purges, Plex syncs, thumbnail cleanups. The
Activity page in the Libraries view reads it, so an action is never just
"Created 1 folder" with no way to see which one.

Stored as JSON lines in the config folder, newest last, trimmed to the
last MAX_ENTRIES.
"""

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

from .config import CONFIG_DIR

log = logging.getLogger("asset-monitor.activity")

ACTIVITY_FILE = os.path.join(CONFIG_DIR, "activity.jsonl")
MAX_ENTRIES = 3000
MAX_ITEMS = 1000          # per entry; the count keeps the true total
KINDS = ("poster", "folders", "cleanup", "sync", "thumbnails")

_lock = threading.Lock()
_appends = 0


def record(kind, summary, items=None, trigger="", level="info"):
    """Append one entry. Never raises: logging must not break an action."""
    global _appends
    items = [str(i) for i in (items or [])]
    entry = {
        "id": f"{time.time_ns():x}",
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": kind,
        "summary": summary,
        "count": len(items),
        "items": items[:MAX_ITEMS],
        "trigger": trigger,
        "level": level,
    }
    try:
        with _lock:
            os.makedirs(os.path.dirname(ACTIVITY_FILE), exist_ok=True)
            with open(ACTIVITY_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            _appends += 1
            if _appends % 200 == 0:
                _trim()
    except (OSError, ValueError) as e:
        log.warning("Could not write activity log: %s", e)
    return entry


def _trim():
    try:
        with open(ACTIVITY_FILE, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return
    if len(lines) <= MAX_ENTRIES:
        return
    tmp = ACTIVITY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(lines[-MAX_ENTRIES:])
    os.replace(tmp, ACTIVITY_FILE)


def read(limit=300, kind=None, since=None):
    """Entries newest first. ``since``: only entries with ts after it."""
    try:
        with _lock, open(ACTIVITY_FILE, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if since and e.get("ts", "") <= since:
            break
        if kind and e.get("kind") != kind:
            continue
        out.append(e)
        if len(out) >= limit:
            break
    return out


def latest_ts():
    entries = read(limit=1)
    return entries[0]["ts"] if entries else None
