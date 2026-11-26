"""Asset Monitor — FastAPI application."""

import asyncio
import logging
import os
from urllib.parse import quote
import threading
import time
from datetime import datetime, timezone

from . import __version__
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import activity
from . import assets as assets_mod
from . import cleanup as cleanup_mod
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


_last_purge = 0.0


def _maybe_purge_trash():
    """Daily: drop trash batches past their retention."""
    global _last_purge
    if time.time() - _last_purge < CLEANUP_INTERVAL:
        return
    _last_purge = time.time()
    try:
        purged = cleanup_mod.purge_expired()
        if purged:
            activity.record("cleanup", f"Emptied {len(purged)} trash batch{'es' if len(purged) != 1 else ''} "
                            f"older than {cleanup_mod.RETENTION_DAYS} days", purged, trigger="daily")
    except Exception as e:
        log.warning("Trash purge failed: %s", e)


def _periodic_sync_loop():
    while not _stop_event.wait(60):
        settings, _ = config.get_settings()
        _maybe_cleanup(settings)
        _maybe_purge_trash()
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


def _candidates(fresh=False):
    # The review list must match the disk, not whatever the watcher last saw
    # (a library folder deleted and recreated can leave the index stale).
    if fresh:
        STATE.rescan_assets()
    settings, _ = config.get_settings()
    return cleanup_mod.find_candidates(settings["assets_dir"], STATE.asset_index_snapshot(),
                                       STATE.used_folders(), STATE.plex_folder_names(),
                                       STATE.collection_folders())


@app.get("/api/cleanup")
def api_cleanup():
    """Folders nothing uses, for the Cleanup review screen."""
    items = _candidates(fresh=True)
    for it in items:
        it["thumb"] = f"/assets/api/thumb?rel={quote(it['poster'])}" if it["poster"] else None
    counts = {}
    for it in items:
        counts[it["reason"]] = counts.get(it["reason"], 0) + 1
    return {"items": items, "counts": counts, "synced": STATE.snapshot is not None,
            "trash": {"available": cleanup_mod.trash_available(), "path": cleanup_mod.TRASH_DIR,
                      "retention_days": cleanup_mod.RETENTION_DAYS}}


async def _json_items(request):
    try:
        body = await request.json()
        items = body.get("items") if isinstance(body, dict) else None
        if not isinstance(items, list):
            raise ValueError
        return [i for i in items if isinstance(i, dict)]
    except ValueError:
        return None


@app.post("/api/cleanup/trash")
async def api_cleanup_trash(request: Request):
    items = await _json_items(request)
    if items is None:
        return JSONResponse({"error": "expected {items: [{lib, folder}]}"}, status_code=400)
    settings, _ = config.get_settings()
    try:
        moved, failed = await asyncio.to_thread(
            lambda: cleanup_mod.move_to_trash(settings["assets_dir"], items, _candidates()))
    except cleanup_mod.CleanupError as e:
        return JSONResponse({"error": str(e)}, status_code=409)
    if moved:
        activity.record("cleanup", f"Moved {len(moved)} folder{'s' if len(moved) != 1 else ''} to the trash",
                        [f"{m['lib']}/{m['folder']}" for m in moved], trigger="Cleanup")
    if failed:
        activity.record("cleanup", f"{len(failed)} folders could not be moved to the trash",
                        [f"{f['item'].get('lib')}/{f['item'].get('folder')}: {f['error']}" for f in failed],
                        trigger="Cleanup", level="error")
    threading.Thread(target=STATE.rescan_assets, daemon=True).start()
    return {"moved": moved, "failed": failed}


@app.post("/api/cleanup/merge")
async def api_cleanup_merge(request: Request):
    items = await _json_items(request)
    if items is None:
        return JSONResponse({"error": "expected {items: [{lib, folder}]}"}, status_code=400)
    settings, _ = config.get_settings()
    merged, failed = await asyncio.to_thread(
        lambda: cleanup_mod.merge(settings["assets_dir"], items, _candidates()))
    if merged:
        activity.record("cleanup", f"Merged posters into {len(merged)} Plex folder{'s' if len(merged) != 1 else ''}",
                        [f"{m['lib']}/{m['from']} → {m['folder']}" for m in merged], trigger="Cleanup")
    threading.Thread(target=STATE.rescan_assets, daemon=True).start()
    return {"merged": merged, "failed": failed}


@app.get("/api/folders/missing")
def api_folders_missing():
    """Titles and collections that would get an empty asset folder (preview)."""
    missing = STATE.missing_folders()
    by_lib, by_kind = {}, {"title": 0, "collection": 0}
    for lib, _, kind in missing:
        by_lib[lib] = by_lib.get(lib, 0) + 1
        by_kind[kind] += 1
    return {"count": len(missing), "by_library": by_lib, "by_kind": by_kind,
            "sample": [f"{lib}/{folder}" for lib, folder, _ in missing[:8]]}


@app.post("/api/folders/create")
async def api_folders_create():
    created = await asyncio.to_thread(STATE.create_missing_folders, "Create now")
    return {"created": len(created), "folders": created}


@app.get("/api/activity")
def api_activity(limit: int = 300, kind: str = "", since: str = ""):
    limit = max(1, min(limit, 3000))
    return {"entries": activity.read(limit, kind or None, since or None),
            "latest": activity.latest_ts()}


@app.get("/api/trash")
def api_trash():
    return {"items": cleanup_mod.list_trash(), "available": cleanup_mod.trash_available(),
            "retention_days": cleanup_mod.RETENTION_DAYS}


@app.post("/api/trash/restore")
async def api_trash_restore(request: Request):
    items = await _json_items(request)
    if items is None:
        return JSONResponse({"error": "expected {items: [{batch, lib, folder}]}"}, status_code=400)
    settings, _ = config.get_settings()
    restored, failed = await asyncio.to_thread(cleanup_mod.restore, settings["assets_dir"], items)
    if restored:
        activity.record("cleanup", f"Restored {len(restored)} folder{'s' if len(restored) != 1 else ''} from the trash",
                        [f"{r['lib']}/{r['folder']}" for r in restored], trigger="Trash")
    threading.Thread(target=STATE.rescan_assets, daemon=True).start()
    return {"restored": restored, "failed": failed}


@app.post("/api/trash/delete")
async def api_trash_delete(request: Request):
    items = await _json_items(request)
    if items is None:
        return JSONResponse({"error": "expected {items: [{batch, lib, folder}]}"}, status_code=400)
    removed = await asyncio.to_thread(cleanup_mod.delete_forever, items)
    if removed:
        activity.record("cleanup", f"Deleted {removed} folder{'s' if removed != 1 else ''} from the trash for good",
                        [f"{i.get('lib')}/{i.get('folder')}" for i in items], trigger="Trash")
    return {"removed": removed}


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

    if after["create_asset_folders"] and not before["create_asset_folders"]:
        threading.Thread(target=STATE.create_missing_folders, args=("setting turned on",),
                         daemon=True).start()
    if (after["assets_dir"] != before["assets_dir"]
            or after["asset_folders"] != before["asset_folders"]):
        WATCHER.start(after["assets_dir"], after["asset_folders"])
        threading.Thread(target=STATE.rescan_assets, daemon=True).start()
    sync_recommended = any(after[k] != before[k]
                           for k in ("plex_url", "plex_token", "source", "tmdb_api_key"))
    values, sources = config.masked_settings()
    return {"values": values, "sources": sources, "sync_recommended": sync_recommended}


static_dir = os.path.join(os.path.dirname(__file__), "static")
app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")
