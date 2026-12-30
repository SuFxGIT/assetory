"""Asset Monitor — FastAPI application."""

import logging
import os
import threading
import time
from datetime import datetime, timezone

from . import __version__
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import activity
from . import assets as assets_mod
from . import config
from .state import STATE
from . import thumbs as thumbs_mod
from .thumbs import get_thumb
from .watcher import AssetWatcher

log = logging.getLogger("asset-monitor")

WATCHER = AssetWatcher(STATE)
_stop_event = threading.Event()


def _sync_in_thread():
    threading.Thread(target=STATE.sync, daemon=True).start()


FAILED_SYNC_RETRY = 15 * 60
CLEANUP_INTERVAL = 24 * 3600


def _maybe_cleanup(settings):
    """Daily thumbnail cleanup, when enabled in Settings."""
    if not settings["thumb_cleanup"] or STATE.syncing:
        return
    if time.time() - STATE.last_cleanup < CLEANUP_INTERVAL:
        return
    try:
        STATE.cleanup_thumbs(trigger="daily")
    except Exception as e:  # never let housekeeping stop the sync loop
        log.warning("Thumbnail cleanup failed: %s", e)


def _periodic_sync_loop():
    while not _stop_event.wait(60):
        settings, _ = config.get_settings()
        _maybe_cleanup(settings)
        if not settings["plex_url"] or not settings["plex_token"]:
            continue
        # After a failed sync, wait 15 minutes rather than retrying every
        # minute: last_sync only moves on success.
        if STATE.last_sync_error and time.time() - STATE.last_attempt < FAILED_SYNC_RETRY:
            continue
        last = STATE.status()["last_sync"]
        due = True
        if last:
            try:
                age = (datetime.now(timezone.utc)
                       - datetime.fromisoformat(last)).total_seconds()
                due = age >= settings["sync_interval_minutes"] * 60
            except ValueError:
                pass
        if due and not STATE.syncing:
            log.info("Periodic sync starting")
            STATE.sync()


def start():
    """Load state, start the watcher and the periodic Plex sync.

    Called from assetory's lifespan: Starlette never runs the lifespan
    of a mounted sub-application.
    """
    settings, _ = config.get_settings()
    STATE.load()
    WATCHER.start(settings["assets_dir"], settings["asset_folders"])
    if settings["plex_url"] and settings["plex_token"] and STATE.snapshot is None:
        _sync_in_thread()
    timer = threading.Thread(target=_periodic_sync_loop, daemon=True)
    timer.start()


def stop():
    _stop_event.set()
    WATCHER.stop()


app = FastAPI(title="Asset Monitor", version=__version__)


@app.get("/api/status")
def api_status():
    return STATE.status()


@app.get("/api/libraries")
def api_libraries():
    return STATE.sidebar()


@app.get("/api/libraries/{library_id}/items")
def api_library_items(library_id: str):
    items = STATE.library_items(library_id)
    if items is None:
        return JSONResponse({"error": "unknown library"}, status_code=404)
    return items


@app.get("/api/collections/{collection_id}/items")
def api_collection_items(collection_id: str):
    items = STATE.collection_items(collection_id)
    if items is None:
        return JSONResponse({"error": "unknown collection"}, status_code=404)
    return items


@app.get("/api/items/{rating_key}/seasons")
def api_item_seasons(rating_key: str):
    detail = STATE.item_seasons(rating_key)
    if detail is None:
        return JSONResponse({"error": "unknown show"}, status_code=404)
    return detail


@app.get("/api/dashboard")
def api_dashboard():
    data = STATE.dashboard()
    if data is None:
        return JSONResponse({"error": "not synced yet"}, status_code=404)
    return data


@app.get("/api/thumb")
def api_thumb(rel: str, v: str = "0"):  # v only busts browser caches
    settings, _ = config.get_settings()
    path = get_thumb(settings["assets_dir"], rel)
    if path is None:
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(path, media_type="image/webp",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.post("/api/sync")
def api_sync():
    settings, _ = config.get_settings()
    if not settings["plex_url"] or not settings["plex_token"]:
        return JSONResponse({"error": "Plex URL and token are not configured"},
                            status_code=400)
    if STATE.syncing:
        return JSONResponse({"status": "already syncing"}, status_code=409)
    _sync_in_thread()
    return JSONResponse({"status": "started"}, status_code=202)


@app.get("/api/cache")
def api_cache():
    files, size = thumbs_mod.cache_stats()
    st = STATE.status()
    return {"files": files, "bytes": size,
            "last_cleanup": st["last_cleanup"], "last_cleanup_result": st["last_cleanup_result"]}


@app.post("/api/cache/cleanup")
def api_cache_cleanup():
    removed, freed = STATE.cleanup_thumbs(trigger="Clean now")
    files, size = thumbs_mod.cache_stats()
    return {"removed": removed, "freed": freed, "files": files, "bytes": size}


@app.get("/api/activity")
def api_activity(limit: int = 300, kind: str = "", since: str = ""):
    limit = max(1, min(limit, 3000))
    return {"entries": activity.read(limit, kind or None, since or None),
            "latest": activity.latest_ts()}


@app.post("/api/rescan")
def api_rescan():
    threading.Thread(target=STATE.rescan_assets, daemon=True).start()
    return JSONResponse({"status": "started"}, status_code=202)


@app.get("/api/asset-folders")
def api_asset_folders():
    """Top-level folders of the assets dir plus the current selection, for the picker."""
    values, sources = config.get_settings()
    assets_dir, selected = values["assets_dir"], values["asset_folders"]
    dirs = assets_mod.list_library_dirs(assets_dir)
    on_disk = {d["name"] for d in dirs}
    chosen = set(selected or [])
    return {
        "assets_dir": assets_dir,
        "exists": bool(assets_dir) and os.path.isdir(assets_dir),
        "configured": selected is not None,
        "source": sources["asset_folders"],
        "selected": selected,
        "folders": [{**d, "selected": d["name"] in chosen} for d in dirs],
        "missing": [n for n in (selected or []) if n not in on_disk],
    }


@app.get("/api/settings")
def api_get_settings():
    values, sources = config.masked_settings()
    return {"values": values, "sources": sources}


@app.put("/api/settings")
async def api_put_settings(request: Request):
    try:
        changes = await request.json()
        if not isinstance(changes, dict):
            raise ValueError
    except ValueError:
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)

    before, _ = config.get_settings()
    config.save_settings(changes)
    after, _ = config.get_settings()

    if (after["assets_dir"] != before["assets_dir"]
            or after["asset_folders"] != before["asset_folders"]):
        WATCHER.start(after["assets_dir"], after["asset_folders"])
        threading.Thread(target=STATE.rescan_assets, daemon=True).start()
    sync_recommended = any(after[k] != before[k]
                           for k in ("plex_url", "plex_token", "tmdb_api_key"))
    values, sources = config.masked_settings()
    return {"values": values, "sources": sources, "sync_recommended": sync_recommended}


static_dir = os.path.join(os.path.dirname(__file__), "static")
app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")
