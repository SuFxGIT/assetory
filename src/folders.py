"""Discover and create destination subfolders under the asset root."""
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from src.naming import sanitize_folder_name

logger = logging.getLogger(__name__)


class FolderError(Exception):
    """The asset folder is unusable, or a subfolder name was rejected."""


# Folder names that hold series; checked before films so "anime movies"
# would still read as anime. Everything else is "other" (Demos, Music, ...).
_SHOWS_RE = re.compile(r"\b(tv|shows?|series|anime|kids tv)\b", re.IGNORECASE)
_MOVIES_RE = re.compile(r"\b(movies?|films?|cinema)\b", re.IGNORECASE)

KIND_LABELS = {"movies": "Movies", "shows": "TV & anime", "other": "Other"}


def folder_kind(name: str) -> str:
    """movies | shows | other, from a library folder's name."""
    if _SHOWS_RE.search(name):
        return "shows"
    if _MOVIES_RE.search(name):
        return "movies"
    return "other"


@dataclass(frozen=True)
class Subfolder:
    name: str
    title_count: int

    @property
    def kind(self) -> str:
        return folder_kind(self.name)


def grouped(subfolders: list["Subfolder"]) -> list[tuple[str, list["Subfolder"]]]:
    """Subfolders in display groups: Movies, TV & anime, Other (empty ones
    dropped), each alphabetical."""
    out = []
    for kind, label in KIND_LABELS.items():
        members = [f for f in subfolders if f.kind == kind]
        if members:
            out.append((label, members))
    return out


def list_subfolders(asset_root: Path) -> list[Subfolder]:
    """Top-level directories under the asset root, alphabetical.

    Returns an empty list when the mount is missing so the UI can render an
    empty state rather than a stack trace.
    """
    if not asset_root.is_dir():
        logger.warning("Asset folder %s is not mounted", asset_root)
        return []

    found: list[Subfolder] = []
    for entry in sorted(asset_root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        try:
            count = sum(1 for child in entry.iterdir() if child.is_dir())
        except OSError:
            count = 0
        found.append(Subfolder(name=entry.name, title_count=count))
    return found


def create_subfolder(asset_root: Path, name: str) -> Subfolder:
    """Create a new top-level subfolder and return it.

    A name carrying path syntax is refused outright rather than quietly
    rewritten: sanitising "../../escape" down to "escape" is safe, but it
    creates something the person did not ask for.
    """
    raw = name.strip()
    if any(token in raw for token in ("/", "\\", "..")):
        raise FolderError(
            "Folder names cannot contain slashes or “..”. Use a plain name like “Posters”."
        )

    safe = sanitize_folder_name(raw)
    if not safe:
        raise FolderError("Enter a folder name using letters, numbers, spaces or dashes.")

    if not asset_root.is_dir():
        raise FolderError(f"The asset folder {asset_root} is not mounted.")

    target = (asset_root.resolve() / safe).resolve()
    if target.parent != asset_root.resolve():
        raise FolderError("Folder names cannot contain path separators.")

    try:
        target.mkdir(exist_ok=True)
    except OSError as exc:
        raise FolderError(f"Could not create {safe}: {exc}") from exc

    return Subfolder(name=safe, title_count=0)


def existing_titles(asset_root: Path, subfolder: str) -> list[str]:
    """Title folders already inside a subfolder, for match-before-create."""
    base = asset_root / subfolder
    if not base.is_dir():
        return []
    return sorted(
        (p.name for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")),
        key=str.lower,
    )
