"""Shared plumbing for every screen: settings, templates, rendering, toasts,
and the missing-poster target folder.

Poster sources live in src/providers/; each one renders its own pages with
these helpers, so a new source does not repeat any of this.
"""
import asyncio
import unicodedata
from pathlib import Path
from urllib.parse import urlencode

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from src import folders, target as target_mod
from src.config_loader import load_settings
from src.icons import icon

BASE_DIR = Path(__file__).resolve().parent.parent
settings = load_settings()

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
# Static files are served with an ETag but no Cache-Control, so browsers fall
# back to heuristic caching and can hold a stale stylesheet. Since the markup
# and the CSS change together, a stale sheet renders the new markup unstyled.
# Stamping the newest asset mtime onto the URLs makes every change a new URL.
def _asset_version() -> str:
    newest = 0.0
    # The Libraries script is served from the Asset Monitor package, so it
    # has to count too or a change to it alone keeps the old URL.
    for root in (BASE_DIR / "static", BASE_DIR / "src" / "assetmon" / "static"):
        for path in root.rglob("*"):
            if path.is_file():
                newest = max(newest, path.stat().st_mtime)
    return str(int(newest))


ASSET_VERSION = _asset_version()

templates.env.globals["icon"] = icon
templates.env.globals["v"] = ASSET_VERSION
templates.env.globals["grouped_folders"] = folders.grouped
templates.env.globals["target_applies"] = lambda p, group, t: target_mod.applies(
    p, group.posters, group.cover.poster_id if group.cover else None, t)


def is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def selected_folders():
    """Top-level folders ticked in Settings → Choose folders, or None when
    nothing has been chosen yet (then every folder counts)."""
    from src.assetmon.config import get_settings  # late: keeps imports one-way
    chosen = get_settings()[0]["asset_folders"]
    return None if chosen is None else {unicodedata.normalize("NFC", n) for n in chosen}


def _list_destinations():
    found = folders.list_subfolders(settings.asset_folder)
    chosen = selected_folders()
    if chosen is None:
        return found
    return [f for f in found if unicodedata.normalize("NFC", f.name) in chosen]


async def subfolders():
    """Destination folders: the ticked ones only, so the dropdown, the
    Libraries view and Cleanup all work on the same set. Counting titles
    stats every folder, so it runs off the event loop."""
    return await asyncio.to_thread(_list_destinations)


async def render(request: Request, full: str, partial: str, ctx: dict) -> HTMLResponse:
    """Render the fragment for htmx, the whole page for a direct visit.

    Only a full page draws the masthead, so only it needs the folder list.
    """
    ctx = {"request": request, "settings": settings, **ctx}
    if is_htmx(request):
        return templates.TemplateResponse(request, partial, ctx)
    ctx["subfolders"] = await subfolders()
    return templates.TemplateResponse(request, full, ctx)


def folder_format_for(year: str) -> str:
    """Pick the naming format from the poster's own data, not the section.

    A collection set mixes both kinds: the collection artwork carries no year
    and wants a bare name, while its members are individual films that do have
    years and must land in "Title (Year)" folders or a media server will not
    match them. Choosing by section got the members wrong.
    """
    return settings.folder_format if year else settings.collection_folder_format


def toast(request: Request, level: str, title: str, message: str, status: int = 200) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "partials/toast.html",
        {"request": request, "level": level, "toast_title": title, "message": message},
        status_code=status,
    )


def target_ctx(into: str, lib: str, year: str = "", term: str = "", section: str = "") -> dict:
    """Template context for an active missing-poster target (see src/target.py).

    The target rides along in the URL as into/lib/year; target_qs re-appends
    it to every link so it survives search -> title -> set.
    """
    t = target_mod.make_target(into, lib, year, term, section)
    if not t.active:
        return {"into": "", "lib": "", "target": t, "target_qs": ""}
    q = {"into": t.into, "lib": t.lib}
    if t.year:
        q["year"] = t.year
    return {"into": t.into, "lib": t.lib, "target": t,
            "target_qs": "&" + urlencode(q)}


def resolve_target(subfolder: str, folder_name: str, lib: str):
    """(subfolder, target folder, error-toast factory) for a save request.

    folder_name is only ever sent for a missing-poster target, and is used
    verbatim (see src/target.py). lib, when sent, must be an existing
    top-level folder and replaces the dropdown's choice.
    """
    def fail(msg):
        return None, None, lambda request: toast(request, "error", "Bad target folder", msg, status=400)

    target_folder = ""
    if folder_name:
        target_folder = target_mod.safe_component(folder_name)
        if not target_folder:
            return fail("That folder name cannot be used.")
    if lib:
        lib = target_mod.safe_component(lib)
        if not lib or not (settings.asset_folder / lib).is_dir():
            return fail("The library folder for this title does not exist in the asset folder.")
        subfolder = lib
    return subfolder, target_folder, None
