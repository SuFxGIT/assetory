"""Settings: hardcoded defaults <- environment variables <- /config/settings.json (user-saved)."""

import json
import os
import tempfile
import threading
import unicodedata

# Built into assetory: Asset Monitor keeps its own files (settings.json,
# state.json, thumbnail cache) in a subfolder next to Assetory's config.yml.
CONFIG_DIR = os.environ.get(
    "ASSETMON_CONFIG_DIR",
    os.path.join(os.path.dirname(os.environ.get("CONFIG_PATH", "/config/config.yml")),
                 "asset-monitor"))
SETTINGS_FILE = os.path.join(CONFIG_DIR, "settings.json")

DEFAULTS = {
    "plex_url": "",
    "plex_token": "",
    "tmdb_api_key": "",
    "source": "plex",  # "plex" | "tmdb"
    "assets_dir": os.environ.get("ASSET_FOLDER", "/asset_folder"),
    # None = not chosen yet (everything is scanned and shown, UI prompts on start);
    # otherwise a non-empty list of top-level folder names under assets_dir.
    "asset_folders": None,
    "sync_interval_minutes": 360,
    # Delete cached thumbnails whose poster was replaced or removed, once a day.
    "thumb_cleanup": True,
    # Like Kometa's create_asset_folders: an empty folder for every Plex title
    # (named after its media folder) and collection (named after it) that has
    # none. Runs after each sync.
    "create_asset_folders": False,
}

ENV_MAP = {
    "plex_url": "PLEX_URL",
    "plex_token": "PLEX_TOKEN",
    "tmdb_api_key": "TMDB_API_KEY",
    "source": "SOURCE_OF_TRUTH",
    "assets_dir": "ASSETS_DIR",
    "asset_folders": "ASSET_FOLDERS",  # comma-separated
    "sync_interval_minutes": "SYNC_INTERVAL_MINUTES",
    "thumb_cleanup": "THUMB_CLEANUP",
    "create_asset_folders": "CREATE_ASSET_FOLDERS",
}

SECRET_KEYS = {"plex_token", "tmdb_api_key"}
# Set by the container, never from the web: in Assetory the asset folder is the
# mount that ThePosterDB saves go to as well, so Libraries and Cleanup must read
# the same one. A stored value from the standalone Asset Monitor is ignored.
FIXED_KEYS = {"assets_dir"}
BOOL_KEYS = {"thumb_cleanup", "create_asset_folders"}
MASK = "••••••••"

_lock = threading.Lock()


def _coerce(key, value):
    if key == "sync_interval_minutes":
        try:
            return max(5, int(value))
        except (TypeError, ValueError):
            return DEFAULTS[key]
    if key == "source":
        value = str(value).strip().lower()
        return value if value in ("plex", "tmdb") else DEFAULTS[key]
    if key == "asset_folders":
        return _coerce_folders(value)
    if key in BOOL_KEYS:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() not in ("0", "false", "no", "off")
    return str(value).strip()


def _coerce_folders(value):
    """Comma-separated string or list -> ordered, deduped list of NFC names, or None.

    Only bare directory names are accepted (no path separators, no hidden dirs).
    An empty selection collapses to None ("not configured") so there is never a
    state that hides every folder.
    """
    if value is None:
        return None
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, (list, tuple)):
        parts = value
    else:
        return None
    out = []
    for part in parts:
        name = unicodedata.normalize("NFC", str(part)).strip()
        if not name or name in (".", "..") or "/" in name or "\\" in name \
                or name.startswith("."):
            continue
        if name not in out:
            out.append(name)
    return out or None


def _load_user_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic_write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def get_settings():
    """Effective settings dict plus per-key origin ("default"|"env"|"user")."""
    with _lock:
        user = _load_user_settings()
    values, sources = {}, {}
    for key, default in DEFAULTS.items():
        value, source = default, "default"
        env_val = os.environ.get(ENV_MAP[key])
        if env_val not in (None, ""):
            value, source = env_val, "env"
        if key in user and user[key] not in (None, "") and key not in FIXED_KEYS:
            value, source = user[key], "user"
        values[key] = _coerce(key, value)
        sources[key] = source
    return values, sources


def save_settings(changes):
    """Persist user-changed keys. Masked/unchanged secrets are ignored."""
    with _lock:
        user = _load_user_settings()
        for key, value in changes.items():
            if key not in DEFAULTS or key in FIXED_KEYS:
                continue
            if key in SECRET_KEYS and (value == MASK or MASK in str(value)):
                continue
            if value in (None, ""):
                user.pop(key, None)  # cleared field falls back to env/default
                continue
            coerced = _coerce(key, value)
            if coerced is None:
                user.pop(key, None)  # e.g. empty folder selection -> not configured
            else:
                user[key] = coerced
        atomic_write_json(SETTINGS_FILE, user)


def masked_settings():
    values, sources = get_settings()
    out = {}
    for key, value in values.items():
        if key in SECRET_KEYS and value:
            out[key] = MASK
        else:
            out[key] = value
    return out, sources
