"""FastAPI application — search ThePosterDB, browse a title's posters, save one.

Every screen is server-rendered. htmx swaps regions and pushes the URL, so
the address bar always carries the full state: term, section, title, every
filter, and the page number. A refresh or a shared link restores exactly what
was on screen.
"""
import logging
import os
from contextlib import asynccontextmanager
from urllib.parse import urlencode, urlparse
from pathlib import Path

import httpx
from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from src import folders, scraper
from src.assetmon import main as assetmon
from src.cache import BytesCache, TTLCache
from src.config_loader import load_settings
from src.downloader import DownloadError, download_poster
from src.http_utils import download_headers
from src.icons import icon
from src.naming import build_folder_name, poster_stem, sanitize_folder_name

logging.basicConfig(
    level=getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("assetory")

BASE_DIR = Path(__file__).resolve().parent.parent
settings = load_settings()
page_cache = TTLCache(ttl_seconds=settings.cache_ttl_seconds)
thumb_cache = BytesCache()

# Thumbnails are proxied rather than hotlinked. The CDN serves them happily
# to the container, but a browser on a different egress path can be blocked
# by Cloudflare, which leaves the grid full of broken images. Only this exact
# host is ever fetched, so the endpoint cannot be used as an open proxy.
THUMB_HOST = "images.theposterdb.com"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """One shared HTTP client for the app's lifetime — keeps connections warm."""
    async with httpx.AsyncClient(http2=False) as client:
        app.state.http = client
        logger.info("assetory ready — asset folder: %s", settings.asset_folder)
        if not settings.asset_folder.is_dir():
            logger.warning("Asset folder %s is not mounted; downloads will fail",
                           settings.asset_folder)
        # Asset Monitor is mounted at /assets; Starlette does not run a mounted
        # app's lifespan, so its watcher and Plex sync are started here.
        assetmon.start()
        try:
            yield
        finally:
            assetmon.stop()


app = FastAPI(title="assetory", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.get("/assets", include_in_schema=False)
@app.get("/assets/", include_in_schema=False)
async def assets_redirect():
    # Asset Monitor's page is the home page now; /assets only serves its API
    # and scripts.
    return RedirectResponse("/", status_code=307)


app.mount("/assets", assetmon.app, name="assets")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
# Static files are served with an ETag but no Cache-Control, so browsers fall
# back to heuristic caching and can hold a stale stylesheet. Since the markup
# and the CSS change together, a stale sheet renders the new markup unstyled.
# Stamping the newest asset mtime onto the URLs makes every change a new URL.
def _asset_version() -> str:
    newest = 0.0
    for path in (BASE_DIR / "static").rglob("*"):
        if path.is_file():
            newest = max(newest, path.stat().st_mtime)
    return str(int(newest))


ASSET_VERSION = _asset_version()

templates.env.globals["icon"] = icon
templates.env.globals["v"] = ASSET_VERSION
templates.env.globals["SECTIONS"] = scraper.SECTIONS


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def _render(request: Request, full: str, partial: str, ctx: dict) -> HTMLResponse:
    """Render the fragment for htmx, the whole page for a direct visit."""
    ctx = {"request": request, "settings": settings, **ctx}
    template = partial if _is_htmx(request) else full
    return templates.TemplateResponse(request, template, ctx)


async def _fetch_cached(url: str) -> str:
    cached = page_cache.get(url)
    if cached is not None:
        logger.debug("Cache hit: %s", url)
        return cached
    html = await scraper.fetch(app.state.http, url)
    page_cache.set(url, html)
    return html


def _folder_format_for(year: str) -> str:
    """Pick the naming format from the poster's own data, not the section.

    A collection set mixes both kinds: the collection artwork carries no year
    and wants a bare name, while its members are individual films that do have
    years and must land in "Title (Year)" folders or a media server will not
    match them. Choosing by section got the members wrong.
    """
    return settings.folder_format if year else settings.collection_folder_format


def _toast(request: Request, level: str, title: str, message: str, status: int = 200) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "partials/toast.html",
        {"request": request, "level": level, "toast_title": title, "message": message},
        status_code=status,
    )


def _target(into: str, lib: str) -> dict:
    """The existing asset folder a "missing poster" click is filling.

    Carried in the URL from the missing list through search, title and set,
    so a save lands in the folder that was empty rather than one named from
    ThePosterDB's spelling of the title. Both halves are sanitised; the
    downloader also refuses anything that resolves outside the asset root.
    """
    into, lib = sanitize_folder_name(into), sanitize_folder_name(lib)
    if not (into and lib):
        return {"into": "", "lib": "", "target_qs": ""}
    return {"into": into, "lib": lib,
            "target_qs": "&" + urlencode({"into": into, "lib": lib})}


# ── screens ───────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """Home page: Asset Monitor's libraries, under Assetory's masthead."""
    return templates.TemplateResponse(request, "home.html", {
        "request": request,
        "settings": settings,
        "home": True,
        "section": settings.default_section,
        "term": "",
        "subfolders": folders.list_subfolders(settings.asset_folder),
    })


@app.get("/search", response_class=HTMLResponse)
async def search(
    request: Request,
    term: str = Query("", max_length=200),
    section: str = Query(""),
    year: str = Query("", max_length=4),
    into: str = Query("", max_length=255),
    lib: str = Query("", max_length=255),
):
    section = (section or settings.default_section).lower()
    term = term.strip()

    ctx = {
        "term": term,
        "section": section,
        "year": year,
        **_target(into, lib),
        "subfolders": folders.list_subfolders(settings.asset_folder),
        "results": [],
        "error": None,
    }

    if not term:
        # Nothing to search: back to the libraries. htmx needs a full redirect,
        # since the home page is not a fragment it can swap in.
        if _is_htmx(request):
            return Response(status_code=204, headers={"HX-Redirect": "/"})
        return RedirectResponse("/", status_code=303)

    try:
        url = scraper.search_url(term, section)
        html = await _fetch_cached(url)
        ctx["results"] = scraper.parse_search(html, section)
    except scraper.ScraperError as exc:
        logger.warning("Search failed for %r in %s: %s", term, section, exc)
        ctx["error"] = str(exc)

    return _render(request, "index.html", "partials/search_results.html", ctx)


@app.get("/title/{poster_id}", response_class=HTMLResponse)
async def title_posters(
    request: Request,
    poster_id: str,
    term: str = Query(""),
    section: str = Query(""),
    page: int = Query(1, ge=1, le=200),
    into: str = Query("", max_length=255),
    lib: str = Query("", max_length=255),
):
    """A title's poster grid. Unrecognised query params pass straight through
    to ThePosterDB as filters, so a new filter appearing on the site needs no
    change here."""
    if not poster_id.isdigit():
        return _toast(request, "error", "Bad request", "That title id is not valid.", status=400)

    reserved = {"term", "section", "page", "subfolder", "into", "lib"}
    active = {k: v for k, v in request.query_params.items() if k not in reserved and v}
    if not active:
        active = dict(settings.default_filters)

    ctx = {
        "term": term,
        "section": (section or settings.default_section).lower(),
        "subfolders": folders.list_subfolders(settings.asset_folder),
        "active_filters": active,
        **_target(into, lib),
        "error": None,
        "poster_page": None,
    }

    try:
        url = scraper.poster_page_url(poster_id, active, page)
        html = await _fetch_cached(url)
        ctx["poster_page"] = scraper.parse_poster_page(html, poster_id, page)
    except scraper.ScraperError as exc:
        logger.warning("Poster page %s failed: %s", poster_id, exc)
        ctx["error"] = str(exc)

    return _render(request, "title.html", "partials/poster_grid.html", ctx)


@app.get("/set/{set_id}", response_class=HTMLResponse)
async def poster_set(
    request: Request,
    set_id: str,
    term: str = Query(""),
    section: str = Query(""),
    from_title: str = Query(""),
    into: str = Query("", max_length=255),
    lib: str = Query("", max_length=255),
):
    """A set: its posters, plus any linked sets, each downloadable whole."""
    if not set_id.isdigit():
        return _toast(request, "error", "Bad request", "That set id is not valid.", status=400)

    ctx = {
        "term": term,
        "section": (section or settings.default_section).lower(),
        "from_title": from_title,
        **_target(into, lib),
        "subfolders": folders.list_subfolders(settings.asset_folder),
        "error": None,
        "set_page": None,
    }

    try:
        html = await _fetch_cached(scraper.set_url(set_id))
        ctx["set_page"] = scraper.parse_set_page(html, set_id)
    except scraper.ScraperError as exc:
        logger.warning("Set page %s failed: %s", set_id, exc)
        ctx["error"] = str(exc)

    return _render(request, "set.html", "partials/set_view.html", ctx)


# ── actions ───────────────────────────────────────────────────────────────────

@app.post("/download", response_class=HTMLResponse)
async def download(
    request: Request,
    poster_id: str = Form(...),
    title: str = Form(...),
    year: str = Form(""),
    season: str = Form(""),
    subfolder: str = Form(""),
    folder_name: str = Form(""),
    section: str = Form(""),
):
    if not poster_id.isdigit():
        return _toast(request, "error", "Bad request", "That poster id is not valid.", status=400)

    if not subfolder:
        return _toast(request, "error", "Pick a destination",
                      "Choose a folder under the asset folder before downloading.", status=400)

    if not settings.asset_folder.is_dir():
        return _toast(request, "error", "Asset folder not mounted",
                      f"Mount a folder at {settings.asset_folder} and restart the container.",
                      status=500)

    resolved = sanitize_folder_name(folder_name) or \
        build_folder_name(_folder_format_for(year), title, year)
    if not resolved:
        return _toast(request, "error", "Cannot name the folder",
                      "Edit the folder name and try again.", status=400)

    season_num = int(season) if season.isdigit() else None
    stem = poster_stem(season_num)

    try:
        result = await download_poster(
            app.state.http,
            url=scraper.DOWNLOAD_URL_TEMPLATE.format(poster_id=poster_id),
            asset_root=settings.asset_folder,
            subfolder=subfolder,
            folder_name=resolved,
            stem=stem,
        )
    except DownloadError as exc:
        logger.warning("Download of poster %s failed: %s", poster_id, exc)
        return _toast(request, "error", "Download failed", str(exc), status=502)

    verb = "Replaced" if result.replaced else "Saved"
    size = f"{result.bytes_written / 1_048_576:.1f} MB"
    return _toast(
        request, "success", f"{verb} {stem}.{result.path.suffix.lstrip('.')}",
        f"{subfolder}/{resolved} · {size}",
    )


@app.post("/download-set", response_class=HTMLResponse)
async def download_set(
    request: Request,
    set_id: str = Form(...),
    subfolder: str = Form(""),
    section: str = Form(""),
    skip_cover: str = Form(""),
    folder_name: str = Form(""),
):
    """Save a set, optionally without its headline poster.

    Skipping the cover is for topping up a library that already has its
    collection art or show cover and only wants the members — the individual
    films in a collection, or the season posters of a show.

    The site offers a zip at /set/download/<id>, but each poster is fetched
    individually instead: the card metadata already gives an exact title,
    year and season per poster, so naming stays identical to a single save
    and one failure does not lose the rest.
    """
    if not set_id.isdigit():
        return _toast(request, "error", "Bad request", "That set id is not valid.", status=400)
    if not subfolder:
        return _toast(request, "error", "Pick a destination",
                      "Choose a folder under the asset folder before downloading.", status=400)
    if not settings.asset_folder.is_dir():
        return _toast(request, "error", "Asset folder not mounted",
                      f"Mount a folder at {settings.asset_folder} and restart the container.",
                      status=500)

    try:
        html = await _fetch_cached(scraper.set_url(set_id))
        page = scraper.parse_set_page(html, set_id)
    except scraper.ScraperError as exc:
        return _toast(request, "error", "Could not read the set", str(exc), status=502)

    group = next((g for g in page.groups if g.set_id == set_id), None)
    if not group or not group.posters:
        return _toast(request, "error", "Nothing to save",
                      "That set has no posters on it.", status=404)

    skipping = skip_cover == "1"
    wanted = group.members if skipping else group.posters
    if not wanted:
        return _toast(request, "error", "Nothing left to save",
                      "That set is only its cover poster.", status=400)

    # A target folder (from the missing-posters list) takes every poster of a
    # one-title set — a show and its seasons. In a collection set only the
    # collection artwork goes there; each member film keeps its own folder.
    single_title = len({p.title for p in wanted}) == 1
    target = sanitize_folder_name(folder_name)
    cover_id = group.cover.poster_id if group.cover else None

    def folder_for(poster) -> str:
        if target and (single_title or poster.poster_id == cover_id):
            return target
        return build_folder_name(_folder_format_for(poster.year), poster.title, poster.year)

    saved, failed = 0, []
    for poster in wanted:
        resolved = folder_for(poster)
        if not resolved:
            failed.append(poster.display)
            continue
        try:
            await download_poster(
                app.state.http,
                url=poster.download_url,
                asset_root=settings.asset_folder,
                subfolder=subfolder,
                folder_name=resolved,
                stem=poster_stem(poster.season),
            )
            saved += 1
        except DownloadError as exc:
            logger.warning("Set %s: poster %s failed: %s", set_id, poster.poster_id, exc)
            failed.append(poster.display)

    # A collection's posters each land in their own folder, so name the
    # destination rather than implying one folder took everything.
    where = f"{subfolder}/{folder_for(wanted[0])}" if single_title else subfolder
    suffix = ", cover skipped" if skipping else ""

    if failed and not saved:
        return _toast(request, "error", "Set failed",
                      f"None of the {len(failed)} posters saved.", status=502)
    if failed:
        return _toast(request, "error", f"Saved {saved} of {saved + len(failed)}",
                      f"{where} · failed: {', '.join(failed[:3])}")
    return _toast(request, "success",
                  f"Saved {saved} poster{'s' if saved != 1 else ''}{suffix}", where)


@app.post("/folders", response_class=HTMLResponse)
async def create_folder(request: Request, name: str = Form(...)):
    try:
        created = folders.create_subfolder(settings.asset_folder, name)
    except folders.FolderError as exc:
        return _toast(request, "error", "Could not create folder", str(exc), status=400)

    return templates.TemplateResponse(request, "partials/destination.html", {
        "request": request,
        "subfolders": folders.list_subfolders(settings.asset_folder),
        "selected": created.name,
        "created": created.name,
    })


@app.get("/thumb")
async def thumb(u: str = Query(..., max_length=500)):
    """Fetch one poster thumbnail through the container and cache it."""
    parsed = urlparse(u)
    if parsed.scheme != "https" or parsed.netloc != THUMB_HOST:
        return Response(status_code=400, content=b"")

    cached = thumb_cache.get(u)
    if cached is not None:
        data, content_type = cached
        return Response(
            content=data,
            media_type=content_type,
            headers={"Cache-Control": "public, max-age=86400", "X-Thumb-Cache": "hit"},
        )

    try:
        resp = await app.state.http.get(
            u, headers=download_headers(), follow_redirects=True, timeout=20
        )
    except httpx.RequestError as exc:
        logger.warning("Thumbnail fetch failed for %s: %s", u, exc)
        return Response(status_code=502, content=b"")

    if resp.status_code != 200 or not resp.content:
        logger.warning("Thumbnail %s returned HTTP %d", u, resp.status_code)
        return Response(status_code=resp.status_code if resp.status_code >= 400 else 502, content=b"")

    content_type = resp.headers.get("content-type", "image/webp").split(";")[0]
    thumb_cache.set(u, resp.content, content_type)
    return Response(
        content=resp.content,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=86400", "X-Thumb-Cache": "miss"},
    )


@app.get("/healthz")
async def healthz():
    return JSONResponse({
        "status": "ok",
        "asset_folder": str(settings.asset_folder),
        "asset_folder_mounted": settings.asset_folder.is_dir(),
        "cached_pages": len(page_cache),
        "cached_thumbs": len(thumb_cache),
        "thumb_cache_mb": round(thumb_cache.total_bytes / 1_048_576, 1),
    })
