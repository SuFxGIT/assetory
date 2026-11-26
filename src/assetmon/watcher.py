"""Automatic asset change detection.

Preferred: watchdog (inotify) with a 2s quiet-period debounce (10s cap).
With a folder selection, only the selected top-level folders are watched
recursively, plus a non-recursive watch on the root so newly created top-level
folders are noticed. Without a selection the whole tree is watched.
Fallback (e.g. inotify watch limit exhausted): full rescan every 60s.
Either way a rescan only bumps data_version when the index actually changed.
"""

import logging
import os
import threading
import time

from .assets import nfc

log = logging.getLogger("asset-monitor.watcher")

DEBOUNCE_SECONDS = 2.0
MAX_WAIT_SECONDS = 10.0
POLL_INTERVAL = 60


class AssetWatcher:
    def __init__(self, state):
        self.state = state
        self._observer = None
        self._timer = None
        self._first_event_at = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._poll_thread = None
        self._assets_dir = None
        self._folders = None          # selected top-level names, or None = all
        self._unwatched = []          # selected names missing on disk at start()

    # ---------- debounce ----------

    def _on_event(self, event):
        if getattr(event, "is_directory", False) and event.event_type not in (
                "created", "deleted", "moved"):
            return
        with self._lock:
            now = time.monotonic()
            if self._first_event_at is None:
                self._first_event_at = now
            if self._timer:
                self._timer.cancel()
            waited = now - self._first_event_at
            delay = min(DEBOUNCE_SECONDS, max(0.1, MAX_WAIT_SECONDS - waited))
            self._timer = threading.Timer(delay, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def _fire(self):
        with self._lock:
            self._first_event_at = None
            self._timer = None
        try:
            self.state.rescan_assets()
        except Exception as e:
            log.error("Rescan after fs event failed: %s", e)
        self._rearm_if_needed()

    def _rearm_if_needed(self):
        """Restart the watcher if a selected folder that was missing now exists."""
        if not self._unwatched or self._observer is None:
            return
        try:
            on_disk = {nfc(e.name) for e in os.scandir(self._assets_dir) if e.is_dir()}
        except OSError:
            return
        if any(name in on_disk for name in self._unwatched):
            log.info("Selected folder appeared; restarting watcher")
            self.start(self._assets_dir, self._folders)

    # ---------- lifecycle ----------

    def start(self, assets_dir, folders=None):
        """Watch assets_dir. `folders`: selected top-level names, or None for all."""
        self.stop()
        self._stop.clear()
        self._assets_dir = assets_dir
        self._folders = list(folders) if folders is not None else None
        self._unwatched = []
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer

            handler = FileSystemEventHandler()
            handler.on_any_event = self._on_event
            observer = Observer()
            if self._folders is None:
                observer.schedule(handler, assets_dir, recursive=True)
            else:
                # Root watch (1 inotify watch) catches top-level dirs appearing/vanishing.
                observer.schedule(handler, assets_dir, recursive=False)
                with os.scandir(assets_dir) as it:
                    on_disk = {nfc(e.name): e.path for e in it if e.is_dir()}
                for name in self._folders:
                    path = on_disk.get(name)
                    if path:
                        observer.schedule(handler, path, recursive=True)
                    else:
                        self._unwatched.append(name)
            observer.daemon = True
            observer.start()
            self._observer = observer
            self.state.watcher_mode = "inotify"
            if self._folders is None:
                log.info("Watching %s via inotify", assets_dir)
            else:
                log.info("Watching %d of %d selected folders under %s via inotify",
                         len(self._folders) - len(self._unwatched),
                         len(self._folders), assets_dir)
                if self._unwatched:
                    log.warning("Selected folders not found on disk: %s",
                                ", ".join(self._unwatched))
        except Exception as e:
            log.warning("Filesystem watcher unavailable (%s); falling back to %ds polling. "
                        "On Unraid, raising fs.inotify.max_user_watches usually fixes this.",
                        e, POLL_INTERVAL)
            self.state.watcher_mode = "polling"
            self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
            self._poll_thread.start()

    def _poll_loop(self):
        while not self._stop.wait(POLL_INTERVAL):
            try:
                self.state.rescan_assets()
            except Exception as e:
                log.error("Periodic rescan failed: %s", e)

    def stop(self):
        self._stop.set()
        if self._observer:
            try:
                self._observer.stop()
                self._observer.join(timeout=5)
            except Exception:
                pass
            self._observer = None
        with self._lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            self._first_event_at = None
        self._poll_thread = None
        self._unwatched = []
        self.state.watcher_mode = "disabled"
