"""Assetory — the application.

Home is the Libraries view (src/assetmon, mounted at /assets for its API).
Poster sources plug in from src/providers: each brings a router under its
own prefix and its own templates, and is offered in the masthead and on
every poster in the Libraries view. Shared rendering lives in src/web.py.
"""
import logging
import os
import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from src import folders, progress
from src.assetmon import main as assetmon
from src.providers import DEFAULT, PROVIDERS
from src.assetmon import config as assetmon_config
from src.web import BASE_DIR, render, selected_folders, settings, subfolders, templates, toast

logging.basicConfig(
    level=getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("assetory")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """One shared HTTP client for the app's lifetime — keeps connections warm."""
    async with httpx.AsyncClient(http2=False) as client:
        app.state.http = client
        logger.info("Assetory ready — asset folder: %s — sources: %s",
                    settings.asset_folder, ", ".join(p.name for p in PROVIDERS))
        if not settings.asset_folder.is_dir():
            logger.warning("Asset folder %s is not mounted; downloads will fail",
                           settings.asset_folder)
        # The Libraries app is mounted at /assets; Starlette does not run a
        # mounted app's lifespan, so its watcher and Plex sync start here.
        assetmon.start()
        try:
            yield
        finally:
            assetmon.stop()


app = FastAPI(title="Assetory", lifespan=lifespan)

# Every page's masthead offers the sources; set here because providers
# import src.web for its helpers.
templates.env.globals["PROVIDERS"] = PROVIDERS
templates.env.globals["DEFAULT_PROVIDER"] = DEFAULT
templates.env.globals["PROVIDERS_JSON"] = [p.as_json() for p in PROVIDERS]


@app.middleware("http")
async def refuse_cross_site_writes(request: Request, call_next):
    """Writes only from Assetory's own pages.

    There is no login, so without this any web page open on the LAN could
    post to a save endpoint or /folders, or start a Plex sync, from the
    visitor's browser. Browsers label such requests: Sec-Fetch-Site says
    cross-site, and Origin names a different host.
    """
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        site = request.headers.get("sec-fetch-site")
        origin = request.headers.get("origin")
        foreign_origin = origin and urlparse(origin).netloc != request.headers.get("host")
        if site == "cross-site" or (site is None and foreign_origin):
            return Response(status_code=403, content=b"Cross-site request refused")
    return await call_next(request)


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.get("/assets", include_in_schema=False)
@app.get("/assets/", include_in_schema=False)
async def assets_redirect():
    # The Libraries page is the home page; /assets only serves its API and
    # script.
    return RedirectResponse("/", status_code=307)


app.mount("/assets", assetmon.app, name="assets")

for _provider in PROVIDERS:
    app.include_router(_provider.router)


# Before sources were split out, ThePosterDB's pages lived at the root.
# Old bookmarks and links keep working.
@app.get("/search", include_in_schema=False)
@app.get("/title/{rest:path}", include_in_schema=False)
@app.get("/set/{rest:path}", include_in_schema=False)
async def legacy_redirect(request: Request):
    url = DEFAULT.prefix + request.url.path
    if request.url.query:
        url += "?" + request.url.query
    return RedirectResponse(url, status_code=301)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    """A page for people, JSON for the API: an unknown URL opened in a browser
    gets the masthead and a way back instead of {"detail": "Not Found"}."""
    path = request.url.path
    wants_page = (exc.status_code == 404 and request.method == "GET"
                  and "/api/" not in path and "text/html" in request.headers.get("accept", ""))
    if not wants_page:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))
    resp = await render(request, "not_found.html", "not_found.html",
                        {"path": path, "section": settings.default_section, "term": ""})
    resp.status_code = 404
    return resp


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """Home page: the Libraries view, under the masthead."""
    return templates.TemplateResponse(request, "home.html", {
        "request": request,
        "settings": settings,
        "home": True,
        "section": settings.default_section,
        "term": "",
        "subfolders": await subfolders(),
    })


@app.post("/folders", response_class=HTMLResponse)
async def create_folder(request: Request, name: str = Form(...)):
    try:
        created = folders.create_subfolder(settings.asset_folder, name)
    except folders.FolderError as exc:
        return toast(request, "error", "Could not create folder", str(exc), status=400)

    # The dropdown only lists ticked folders: tick the new one so it shows
    # up, and let the Libraries view start watching it.
    chosen = selected_folders()
    if chosen is not None and created.name not in chosen:
        values, _ = assetmon_config.get_settings()
        assetmon_config.save_settings({"asset_folders": list(values["asset_folders"]) + [created.name]})
        after, _ = assetmon_config.get_settings()
        assetmon.WATCHER.start(after["assets_dir"], after["asset_folders"])
        threading.Thread(target=assetmon.STATE.rescan_assets, daemon=True).start()

    return templates.TemplateResponse(request, "partials/destination.html", {
        "request": request,
        "subfolders": await subfolders(),
        "selected": created.name,
        "created": created.name,
    })


@app.get("/progress")
def progress_jobs():
    """Work in progress, for the progress bar every page draws."""
    return {"jobs": progress.active()}


@app.get("/healthz")
async def healthz():
    return JSONResponse({
        "status": "ok",
        "asset_folder": str(settings.asset_folder),
        "asset_folder_mounted": settings.asset_folder.is_dir(),
        "sources": {p.id: p.health() for p in PROVIDERS},
    })
