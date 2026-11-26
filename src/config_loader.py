"""Load optional defaults from config.yml.

Every value has a working default, so the app runs with no config file at all.
Anything set here is only a starting point — the UI can override it per search.
"""
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from src.naming import DEFAULT_FOLDER_FORMAT

logger = logging.getLogger(__name__)

VALID_SECTIONS = ("movies", "shows", "collections")

_DEFAULT_FILTERS = {
    "textless": "Non-Textless",
    "language": "all",
    "season": "n",
    "sort": "Downloads",
    "variation": "orig",
}


class ConfigError(Exception):
    """config.yml exists but could not be understood."""


@dataclass(frozen=True)
class Settings:
    asset_folder: Path = Path("/asset_folder")
    default_section: str = "shows"
    default_subfolder: str = ""
    folder_format: str = DEFAULT_FOLDER_FORMAT
    collection_folder_format: str = "{CleanTitle}"
    default_filters: dict[str, str] = field(default_factory=lambda: dict(_DEFAULT_FILTERS))
    cache_ttl_seconds: int = 300


def load_settings(config_path: str | None = None) -> Settings:
    """Read config.yml if present, layering env vars and defaults underneath."""
    path = Path(config_path or os.environ.get("CONFIG_PATH", "/config/config.yml"))
    asset_folder = Path(os.environ.get("ASSET_FOLDER", "/asset_folder"))

    raw: dict = {}
    if path.is_file():
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise ConfigError(f"Could not parse {path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise ConfigError(f"{path} must be a YAML mapping")
        logger.info("Loaded settings from %s", path)
    else:
        logger.info("No config file at %s — using defaults", path)

    section = str(raw.get("default_section", "shows")).lower()
    if section not in VALID_SECTIONS:
        raise ConfigError(
            f"default_section is {section!r}; expected one of: {', '.join(VALID_SECTIONS)}"
        )

    filters = dict(_DEFAULT_FILTERS)
    configured = raw.get("default_filters") or {}
    if not isinstance(configured, dict):
        raise ConfigError("default_filters must be a mapping")
    filters.update({str(k): str(v) for k, v in configured.items()})

    return Settings(
        asset_folder=asset_folder,
        default_section=section,
        default_subfolder=str(raw.get("default_subfolder", "")),
        folder_format=str(raw.get("folder_format", DEFAULT_FOLDER_FORMAT)),
        collection_folder_format=str(raw.get("collection_folder_format", "{CleanTitle}")),
        default_filters=filters,
        cache_ttl_seconds=int(raw.get("cache_ttl_seconds", 300)),
    )
