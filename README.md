<p align="center">
  <img src="static/logo.svg" width="96" alt="assetory logo">
</p>

# Assetory

A self-hosted web app for keeping a Kometa/Plex asset folder complete.

The home page shows every Plex library and collection with its posters and
season posters, straight from the asset folder, and marks what is missing.
Click a missing poster and Assetory searches [ThePosterDB](https://theposterdb.com)
for that title; save the one you want and it lands in the right folder, in the
layout Plex, Jellyfin and Kometa expect. The library view updates by itself.

## Libraries (home page)

- Every Plex movie and show library, its collections, and each title's poster
  and season posters as read from the asset folder: grid or table, filter and
  sort (least complete first is the useful one)
- A red dot is a missing poster. Clicking it opens the search for that title in
  the right category and year, with the destination set to the title's asset
  folder (created if it does not exist yet); an amber banner shows where saves
  will go. A show's season bar opens its season posters, and a missing season
  there searches too
- **Sync** pulls libraries and collections from Plex (also on a timer); the
  asset folder is watched, so a saved poster shows up within seconds
- Settings (gear icon): Plex URL and token, optional TMDb key for authoritative
  season counts, which asset folders to scan, and the sync interval. They are
  stored in `/config/asset-monitor/settings.json`, or can come from the
  `PLEX_URL`, `PLEX_TOKEN`, `TMDB_API_KEY` and `SYNC_INTERVAL_MINUTES`
  environment variables

The library view started life as Asset Monitor and is built in whole under
`src/assetmon/`.

## Poster search

- Search **movies**, **shows** or **collections**
- Browse a title's posters as a grid, filtered by textless, language, season,
  sort and variation — the filter options are read off the page itself, so a
  title only offers the seasons, languages and variations it actually has
- Every poster carries two buttons: save this one, or open the set it belongs
  to. The set button shows how many posters the set holds
- A set can be saved whole, or **without its cover** — for a library that
  already has the collection artwork or show cover and only wants the
  individual films or season posters
- Linked sets are listed below the one you opened, each saveable separately
- Create new destination folders from the UI

The address bar carries the whole state — search term, category, title, set,
every filter and the page number — so a refresh or a bookmarked link restores
exactly what was on screen.

## Output layout

Matches the `poster-downloader` project, so both tools can share one asset
folder. A show's posters land together:

```
<asset_folder>/<subfolder>/
  Fallout (2024)/
    poster.png       # show cover
    Season01.png
    Season02.png
```

A collection's members each get their own folder, since each is a separate
title to a media server:

```
<asset_folder>/<subfolder>/
  Star Wars Collection/poster.png     # the collection artwork
  Star Wars (1977)/poster.png
  The Empire Strikes Back (1980)/poster.png
```

Folder names use Radarr's `CleanTitle` rules so they line up with an existing
library. The year in a folder name comes from the poster's own data: ThePosterDB
carries no year on collection artwork, so `Star Wars Collection` is named bare,
while its member films each carry theirs and land as `Star Wars (1977)`.

The name is **never decided by the section being browsed**. It once was, which
meant everything under `collections` was named without a year — correct for the
artwork, which has none, but it stripped the years off nine Star Wars films that
did have them, leaving folders no media server would match.

The file extension comes from the downloaded bytes rather than the URL, because
ThePosterDB mislabels some files. Posters are written to a temp file and
renamed, so an interrupted write cannot leave a partial image where a media
server would index it.

## Running it

```bash
docker compose up -d --build
```

Then open `http://<host>:8688`.

Two mounts matter:

| Mount | Purpose |
|---|---|
| `/asset_folder` | Where posters are written. Its top-level directories become the destination options in the UI. |
| `/config` | Optional `config.yml`. |

Set the host asset path in `docker-compose.yml`.

### Unraid

`unraid/assetory.xml` is a Docker template. Copy it into place and it
appears under **Docker → Add Container → Template**:

```bash
cp unraid/assetory.xml /boot/config/plugins/dockerMan/templates-user/my-assetory.xml
```

It maps port 8688, mounts `/mnt/user/assets/` as the asset folder and
`/mnt/user/appdata/assetory` as config, and runs as `99:100`
(`nobody:users`) so it can write to the share rather than leaving root-owned
files behind.

The GHCR package is private, so make it public or add registry credentials
before Unraid can pull the image.

### Without Docker

```bash
python -m venv .venv && ./.venv/bin/pip install -r requirements.txt
ASSET_FOLDER=/path/to/assets ./.venv/bin/python main.py
```

## Configuration

Everything has a working default, so `config.yml` is optional — the app runs
without one. Copy `config/config.example.yml` to `config/config.yml` to set the
starting category, default destination and default filters.

| Environment variable | Default | |
|---|---|---|
| `ASSET_FOLDER` | `/asset_folder` | Where posters are written |
| `CONFIG_PATH` | `/config/config.yml` | Optional settings file |
| `HOST` | `0.0.0.0` | Bind address |
| `PORT` | `8080` | Container-side port |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |

## How it talks to ThePosterDB

Four things that are easy to get wrong, and worth knowing before extending it:

- **`section` must be lowercase.** `section=Shows` redirects to the homepage;
  `section=shows` returns results.
- **Downloads need no account.** The page's own download button points at
  `/login` when logged out, but `api/assets/<id>/download?performed_by=none`
  serves the full-resolution file anonymously. The same is true of
  `set/download/<id>`, which returns the set as a zip.
- **A set's cover is marked two different ways.** A collection set types its
  artwork `collection` while its members are `movie`. A show set types
  everything `show`, and the cover is the one with no season. Both are checked.
- **Sets are saved poster by poster, not as the zip.** The zip names entries
  `Fallout (2024) - Season 1.png`, but the card metadata already gives an exact
  title, year and season, so fetching individually keeps naming identical to a
  single save and one failure does not lose the rest.

Thumbnails are **proxied through the container** at `/thumb`, not hotlinked.
The CDN serves them to the container without complaint, but Cloudflare blocks
browsers reaching it from another origin, which left the grid full of broken
images. Only `images.theposterdb.com` is ever fetched, so the endpoint cannot
be used as an open proxy. Bytes are held in a bounded LRU and sent with a
one-day `Cache-Control`, so a grid costs about 1.4 MB on first view and nothing
on repeat.

Requests rotate user agents and back off exponentially on 429s. Fetched pages
are cached in memory for five minutes, so flipping a filter back and forth does
not re-hit the site. `robots.txt` permits this; its `Content-Signal` reserves
AI-training rights, which is not what this does.

## Publishing the image

Built and pushed by hand — there is no CI.

```bash
SHA=$(git rev-parse --short HEAD)
IMG=ghcr.io/sufxgit/assetory

docker build -t "$IMG:latest" -t "$IMG:$SHA" .
gh auth token | docker login ghcr.io -u SuFxGIT --password-stdin
docker push "$IMG:latest" && docker push "$IMG:$SHA"
```

The GHCR login needs a token carrying `write:packages`; add it with
`gh auth refresh -s write:packages` if the push is refused. Pull
`python:3.12-slim` first if a build ever hangs before its first step —
BuildKit's registry resolver stalls on hosts whose DNS answers with IPv6 it
cannot route.

## Development

```bash
./.venv/bin/pip install -r requirements-dev.txt
./.venv/bin/python -m pytest
```

95 tests. The parser tests run against real pages captured in
`tests/fixtures/` and are the ones that matter: when ThePosterDB changes its
markup the scraper fails quietly, and only a fixture-backed test notices.

## Stack

FastAPI and Jinja2 render every screen; htmx swaps regions and pushes the URL.
[Basecoat](https://github.com/hunvreus/basecoat) supplies components as prebuilt
CSS and [Lucide](https://lucide.dev) the icons, both vendored locally along with
IBM Plex — so there is no build step, no Node, and nothing fetched from a CDN at
runtime. Static URLs carry a version stamp taken from the newest asset's mtime,
because the files ship with an ETag but no `Cache-Control` and a browser holding
a stale stylesheet renders new markup unstyled.

## Licence and use

Personal project, for personal use. Posters belong to their uploaders and
ThePosterDB; be considerate with request volume.
