"""Write a poster from ThePosterDB to the asset folder.

Layout matches poster-downloader so both tools can share an asset folder:

    <asset_root>/<subfolder>/<Title (Year)>/poster.<ext>
    <asset_root>/<subfolder>/<Title (Year)>/Season01.<ext>
"""
import asyncio
import logging
import re
from urllib.parse import urlparse
from dataclasses import dataclass
from pathlib import Path

import httpx

from src.http_utils import MAX_RETRIES, backoff_seconds, download_headers

logger = logging.getLogger(__name__)

# Canonical extensions written by _ext_from_magic are jpg/png/webp. "jpeg" is
# here only so a file left by another tool is still found and replaced.
_IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "webp")

MAX_POSTER_BYTES = 40 * 1024 * 1024


class DownloadError(Exception):
    """The poster could not be fetched or written."""


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    bytes_written: int
    replaced: bool

    @property
    def display_path(self) -> str:
        return str(self.path)


def _ext_from_magic(data: bytes) -> str:
    """Detect the image type from magic bytes; ThePosterDB mislabels some."""
    if data[:2] == b"\xff\xd8":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return "jpg"


def resolve_destination(asset_root: Path, subfolder: str, folder_name: str) -> Path:
    """Resolve the target directory, refusing anything outside the asset root.

    Guards against a crafted subfolder or folder name escaping the mount.
    """
    root = asset_root.resolve()
    candidate = (root / subfolder / folder_name).resolve()
    if candidate != root and root not in candidate.parents:
        raise DownloadError(f"Destination {candidate} is outside the asset folder")
    return candidate


async def fetch_poster_bytes(client: httpx.AsyncClient, url: str) -> bytes:
    """Download poster bytes, retrying on rate limits and transient failures."""
    site = urlparse(url).hostname or "the poster site"
    for attempt in range(MAX_RETRIES):
        try:
            resp = await client.get(url, headers=download_headers(), follow_redirects=True, timeout=60)
        except httpx.RequestError as exc:
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(backoff_seconds(attempt))
                continue
            raise DownloadError(f"Could not reach {site}: {exc}") from exc

        if resp.status_code == 200:
            if not resp.content:
                if attempt < MAX_RETRIES - 1:
                    await asyncio.sleep(backoff_seconds(attempt))
                    continue
                raise DownloadError(f"{site} returned an empty file")
            if len(resp.content) > MAX_POSTER_BYTES:
                raise DownloadError(
                    f"Poster is {len(resp.content) // 1024 // 1024} MB, over the "
                    f"{MAX_POSTER_BYTES // 1024 // 1024} MB limit"
                )
            return resp.content

        if resp.status_code in (429, 500, 502, 503, 504):
            if attempt < MAX_RETRIES - 1:
                wait = backoff_seconds(attempt)
                logger.warning("HTTP %d downloading %s — waiting %ds", resp.status_code, url, wait)
                await asyncio.sleep(wait)
                continue
            raise DownloadError(f"{site} returned HTTP {resp.status_code}; try again shortly")

        raise DownloadError(f"{site} returned HTTP {resp.status_code}")

    raise DownloadError(f"Gave up after {MAX_RETRIES} attempts")


def _same_slot(dest_dir: Path, stem: str) -> list[Path]:
    """Existing images that fill the same slot as ``stem``: any extension,
    any case, and for seasons any zero-padding (Season1, season01, SEASON001).
    Replacing a poster must clear them all, or Kometa picks one at random."""
    m = re.fullmatch(r"season(\d+)", stem, re.IGNORECASE)
    if m:
        pattern = re.compile(rf"season0*{int(m.group(1))}\.({'|'.join(_IMAGE_EXTENSIONS)})", re.IGNORECASE)
    else:
        pattern = re.compile(rf"{re.escape(stem)}\.({'|'.join(_IMAGE_EXTENSIONS)})", re.IGNORECASE)
    try:
        return [p for p in dest_dir.iterdir() if p.is_file() and pattern.fullmatch(p.name)]
    except OSError:
        return []


def write_poster(data: bytes, dest_dir: Path, stem: str) -> DownloadResult:
    """Write poster bytes as <stem>.<ext>, clearing any other extension."""
    ext = _ext_from_magic(data)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_file = dest_dir / f"{stem}.{ext}"

    replaced = dest_file.exists()
    for other in _same_slot(dest_dir, stem):
        if other != dest_file:
            logger.debug("Removing stale poster %s", other)
            other.unlink()
            replaced = True

    # Write to a temp file then rename, so an interrupted write cannot leave a
    # half-written poster where a media server will pick it up.
    tmp = dest_file.with_suffix(dest_file.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(dest_file)

    return DownloadResult(path=dest_file, bytes_written=len(data), replaced=replaced)


async def download_poster(
    client: httpx.AsyncClient,
    url: str,
    asset_root: Path,
    subfolder: str,
    folder_name: str,
    stem: str,
) -> DownloadResult:
    """Fetch one poster and write it into the asset folder."""
    dest_dir = resolve_destination(asset_root, subfolder, folder_name)
    data = await fetch_poster_bytes(client, url)
    result = write_poster(data, dest_dir, stem)
    logger.info("Saved %s (%d KB)", result.path, result.bytes_written // 1024)
    return result
