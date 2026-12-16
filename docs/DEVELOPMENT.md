# Development notes

Technical details for anyone changing Assetory. For using it, see the
[README](../README.md).

## Running the tests

```bash
python -m venv .venv
./.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
./.venv/bin/python -m pytest
```

The parser tests run against real ThePosterDB pages saved in
`tests/fixtures/`. When the site changes its markup the scraper fails quietly,
and only these tests notice. `tests/test_target.py` pins
the rules for where posters are saved, and `tests/test_libmap.py` which asset
folder a Plex library belongs to. (Housekeeping and folder creation moved to
Posterama.)

Run without Docker:

```bash
ASSET_FOLDER=/path/to/assets CONFIG_PATH=./config/config.yml ./.venv/bin/python main.py
```

## Project layout

| Path | What it is |
|---|---|
| `src/app.py` | The app: home page, folders, health check, mounting the sources and the Libraries API |
| `src/web.py` | Shared page rendering, toasts and target folder handling |
| `src/target.py` | Which folder a "missing poster" save goes into |
| `src/providers/` | Poster sources. `theposterdb/` has the scraper and its routes under `/tpdb` |
| `src/downloader.py`, `src/naming.py` | Downloading, writing posters, Radarr style folder names |
| `src/assetmon/` | The Libraries view: Plex sync, asset scan and watcher, Activity, its API at `/assets/api` |
| `templates/` | Pages. `home.html` is the Libraries view, `theposterdb/` the search pages |
| `static/js/dropdown.js` | The dropdown used for every select |
| `static/css/assets.css` | Styles for the Libraries view |

## How folders are named

Posters are written the way Kometa's `asset_folders` reads them:

```
<asset folder>/<library>/
  Fallout (2024)/
    poster.png
    Season01.png
  Star Wars Collection/poster.png     collection artwork
  Star Wars (1977)/poster.png         each film in its own folder
```

- **Titles** go in a folder named after the Plex media folder. When ThePosterDB
  is the only source of a name, Radarr's `CleanTitle` rules are used. The year
  comes from the poster's own data, never from the section being browsed.
- **Collections** go in the folder Kometa reads. Kometa makes the name valid as
  a folder name first: `\ / : * ? " < > |` are removed and trailing dots and
  spaces stripped. So `Mission: Impossible` becomes `Mission Impossible` and
  `Before...` becomes `Before`. See `kometa_folder_name()` in
  `src/assetmon/assets.py`.
- **A "missing poster" target** (the `into` and `lib` query parameters) is used
  exactly as given, never "cleaned", so a save lands in the existing folder.
- **Replacing** a poster removes every other version of it in that folder, in
  any extension, case or season number padding.
- The file extension comes from the downloaded bytes, since ThePosterDB
  mislabels some files. Posters are written to a temp file and renamed, so an
  interrupted write never leaves half an image behind.

## How it talks to ThePosterDB

- `section` must be lowercase: `section=Shows` redirects to the homepage.
- Downloads need no account. `api/assets/<id>/download?performed_by=none`
  serves the full file.
- A set's cover is marked two ways. Collection sets type the artwork
  `collection` and the films `movie`. Show sets type everything `show`, and
  the cover is the poster with no season.
- Sets are saved poster by poster, not as the zip, so names match single
  saves and one failure doesn't lose the rest.
- Thumbnails are proxied through `/tpdb/thumb`, because Cloudflare blocks some
  browsers from the CDN. Only `images.theposterdb.com` is fetched, so it can't
  be used as an open proxy.
- Requests rotate user agents and back off on 429s. Pages are cached in memory
  for five minutes.

Assetory only reads from Plex. It never changes anything there, and it writes
only into the asset folder and its own config folder.

## Adding a poster source

A source is a package under `src/providers/` that exposes a `PROVIDER`. It
needs:

- a router under its own prefix, for example `/mediux`
- a `search` route that accepts `term`, `section` and the target parameters
  `into`, `lib` and `year`, and passes them through to its save buttons
- the categories it can search

It should save with `src.web.resolve_target` and `src.downloader`, so every
source writes the same layout. Then list it in `PROVIDERS` in
`src/providers/__init__.py`. The label in the search bar becomes a source
picker, and every poster in the Libraries view gets a "Search <source>"
button.

## Publishing the image

There is no CI. Build and push by hand:

```bash
SHA=$(git rev-parse --short HEAD)
IMG=ghcr.io/sufxgit/assetory
docker build -t "$IMG:latest" -t "$IMG:$SHA" .
docker push "$IMG:latest" && docker push "$IMG:$SHA"
```

## Stack

FastAPI and Jinja2 render every screen, and htmx swaps regions and keeps the
URL in sync. The Libraries view is plain JavaScript. Basecoat, Lucide icons
and IBM Plex are bundled in the repo, so there's no build step and nothing is
loaded from a CDN. Static URLs carry a version stamp, so a browser never mixes
an old stylesheet with new markup.
