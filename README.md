<p align="center">
  <img src="static/logo.svg" width="96" alt="Assetory logo">
</p>

<h1 align="center">Assetory</h1>

<p align="center">
  See which posters your Plex libraries are missing, and fill or replace them from ThePosterDB in two clicks.
</p>

<p align="center">
  <a href="https://buymeacoffee.com/sufx"><img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-sufx-FFDD00?logo=buymeacoffee&logoColor=black" alt="Buy me a coffee"></a>
</p>

<p align="center">
  <img src="docs/screenshots/missing.jpg" alt="TV Shows sorted least complete first: missing posters in red, hovering one offers a search" width="900">
</p>

Assetory keeps a [Kometa](https://kometa.wiki) asset folder complete. The home
page lists every Plex library and collection next to the posters and season
posters that are actually on disk, and marks what is missing. Click a missing
poster and Assetory searches [ThePosterDB](https://theposterdb.com) for that
title. The category, year and destination folder are already filled in. Save
the poster you like and it lands in the folder Kometa reads. The library view
updates on its own a moment later.

## Contents

- [Libraries](#libraries)
- [Activity](#activity)
- [Filling or replacing a poster](#filling-or-replacing-a-poster)
- [Poster search](#poster-search)
- [Cleanup](#cleanup)
- [Output layout](#output-layout)
- [Running it](#running-it)
- [Configuration](#configuration)
- [How it talks to ThePosterDB](#how-it-talks-to-theposterdb)
- [Development](#development)

## Libraries

The asset folders ticked in **Settings → Choose folders** are the scope for
everything:
- the libraries in the sidebar;
- the destination dropdown;
- folder creation;
- Cleanup.

Each Plex library is matched to its asset folder, by name or by which folder
holds most of its titles. A library whose folder isn't ticked is ignored
entirely, not attached to another folder. A folder created from the
destination dropdown is ticked automatically.

<img src="docs/screenshots/libraries.jpg" alt="Libraries view: sidebar of Plex libraries, poster grid with a status dot on each poster" width="900">

- **Every Plex movie and show library, with its collections.** Each title shows
  the poster from your asset folder, with a green dot when it is present and a
  red dot when it is missing.
- **Every poster can be searched for.** Hover over it to see **Search
  ThePosterDB**. A missing poster is filled; a present one is replaced (the
  old file goes, whatever its extension or capitalisation).
- **Shows carry a season bar** (`2 / 3`). Click it to see the show's poster
  and every season poster, Specials included.
- **Titles / Collections:** switch a library between its titles and its
  collections. Collections shows every collection poster as a grid. Click a
  poster to search for it, or its "4 titles ›" line to open the collection.
  An open collection shows its poster large, with **Find/Replace on
  ThePosterDB**.
- **Filtering and sorting:** filter by title, and sort by title, year or
  completeness. **Least complete** puts everything that needs work first.
  There is a grid view and a compact table view.
- **Sync** pulls libraries, collections and seasons from Plex, and also runs
  on a timer (every 6 hours by default). The asset folder is watched with
  inotify, so a new poster shows up within seconds without a sync.
- **Settings** (gear icon): set the Plex URL and token, an optional TMDb key
  (for authoritative season lists instead of only the seasons Plex has), and
  which top-level asset folders to scan. **Clean up old thumbnails
  automatically** (on by default) removes, once a day, cached thumbnails of
  posters that were replaced or deleted. **Clean now** does it immediately.
- **Create missing asset folders** (off by default) does what Kometa's
  `create_asset_folders` does. After each sync, every Plex title and
  collection without an asset folder gets an empty one. A title's folder is
  named after its media folder and a collection's after the collection,
  which are the names Kometa looks for. **Create now** shows how many are
  missing and creates them. Collections defined in Kometa but not yet built
  in Plex aren't known to Assetory, so they get no folder until they exist.

<p>
  <img src="docs/screenshots/seasons.jpg" alt="Season posters of a show, one missing" width="445">
  <img src="docs/screenshots/table.jpg" alt="Table view" width="445">
</p>

## Activity

The last five actions are always in **Recent activity** at the bottom of
the sidebar, with a badge for new ones and **View all** to open the full
page. On phones, where the sidebar becomes tabs, Activity is a tab instead.

**Activity** lists everything Assetory
did, newest first, grouped by day, with the exact folders and files each
action touched:
- posters saved or replaced, with their paths;
- asset folders created, whether by **Create now** or automatically after a sync;
- Cleanup moves, merges, restores and permanent deletes, and the daily trash purge;
- Plex syncs and failed syncs;
- thumbnail cleanups.

You can filter by type, or by any folder name using the filter box. A badge
on Activity counts entries added since you last opened it, including actions
that ran in the background. The log is kept in
`/config/asset-monitor/activity.jsonl` (the last 3,000 entries).

## Filling or replacing a poster

1. Click a poster: a red-dot one to fill it, a green-dot one to replace it, or
   any season in a show's season view.
2. Assetory opens a ThePosterDB search for that title, in the right category
   (movies, shows or collections). Results from the matching year are marked
   in amber.
3. An amber **Saving into** banner shows the exact folder the poster will go
   into, for example `TV Shows/Crystal Lake (2026)`. That is the title's
   existing asset folder or, if there isn't one yet, the folder name Kometa
   will look for (Plex's media folder name). The name is used **exactly as it
   is**: `What If... (2021)` or `Mission: Impossible` are never "cleaned" into
   a different folder.
4. Open a title and save a poster, or open a set and save the whole thing.
   - In a show's set, the cover and every season poster go into the show's folder.
   - In a collection set opened for a missing *film*, only that film's
     poster goes into its folder.
   - When you are filling a *collection*, only the collection artwork does.
   - Everything else in the set is named from ThePosterDB as usual.

If ThePosterDB spells the title differently, edit the search box. The target
folder is kept. **Use poster title** drops the target and names folders from
ThePosterDB instead.

<img src="docs/screenshots/search.jpg" alt="Search results for a missing show, with the Saving into banner" width="900">

## Poster search

Use the search box at the top to look up any title, not only the ones in your
libraries. The label on its left names the source being searched.

- Search **movies**, **shows** or **collections**.
- Browse a title's posters as a grid, filtered by textless, language, season,
  sort and variation. The filter options are read off the page itself, so a
  title only offers the seasons, languages and variations it actually has.
- Every poster has two buttons: save this one, or open the set it belongs to.
  The set button shows how many posters the set holds.
- A set can be saved whole, or **without its cover**. That is for a library
  that already has the collection artwork or show cover and only wants the
  individual films or season posters.
- Linked sets are listed below the one you opened, and each can be saved
  separately.
- Pick the destination folder in the top bar, where folders are grouped into
  Movies, TV & anime and Other, with their title counts. You can also create a
  new one there.

The address bar carries the whole state, so a refresh or a bookmark restores
exactly what was on screen. That covers the search term, category, title, set,
every filter, the page number and the target folder.

<img src="docs/screenshots/dropdown.jpg" alt="Destination dropdown grouped into Movies, TV and anime, with title counts" width="900">
<img src="docs/screenshots/posters.jpg" alt="A title's posters with filters" width="900">
<img src="docs/screenshots/set.jpg" alt="A collection set, saveable whole or without its cover" width="900">

<img src="docs/screenshots/mobile.jpg" alt="Phone layout" width="260" align="right">

On a phone, the libraries become a row of tabs, the toolbar wraps and posters
go three to a row. Collections are only in the wider layout.

<br clear="right">

## Cleanup

Kometa only reads the asset folder. It never removes anything from it, so
folders for titles that have left Plex, and empty folders, pile up.
**Cleanup** (in the sidebar, under Housekeeping) lists the asset folders that
nothing uses, grouped by library, for you to review:

<img src="docs/screenshots/cleanup.jpg" alt="Cleanup review: misplaced, empty and unmatched folders with checkboxes" width="900">

| | What it is | What Clean up does | Ticked by default |
|---|---|---|---|
| **Misplaced** | Posters in a folder Kometa doesn't read, while the folder it does read is empty or missing. Titles: `Ajin (2016)` (Plex's media folder) empty next to `Ajin`. Collections: `Mission: Impossible` holds the art, but Kometa reads `Mission Impossible` (see below) | Moves the posters into the folder Kometa reads, creating it if needed | yes |
| **Empty** | A title folder with nothing in it that no Plex title uses, in any top-level folder. Empty folders named after a Plex title are placeholders and are kept | Moves it to the trash | yes |
| **Not in Plex** | Has posters, has a year, but no Plex title matches it | Moves it to the trash | no |
| **Unmatched** | Has posters but no year. Often Kometa collection art for a collection Plex doesn't have yet | Moves it to the trash | no |

**Collection folder names.** Kometa first makes a collection's name valid as
a folder name, then looks for its asset folder: characters like `:` `?` `*`
are removed and trailing dots and spaces stripped. So `Mission: Impossible`
is read from `Mission Impossible`, `Before...` from `Before`, and
`Monsters, Inc.` from `Monsters, Inc`. A folder named exactly like the
collection is ignored. Assetory follows the same rule everywhere: a
collection only counts as having a poster if that folder has one, new
collection folders get that name, and Cleanup offers to merge look-alike
folders into it.

Nothing is deleted outright. Folders move to the trash at
`/trash/<date_time>/<library>/<folder>` and can be restored from the
**Trash** tab, or straight away with **Undo**. Each batch is removed for
good after 30 days (`TRASH_DAYS`). The trash must be **outside** the asset
folder, because Kometa searches several levels deep (`asset_depth`) and
would still read posters inside it.

The **Cleanup Assets** Unraid user script uses the same trash and the same
layout, so anything it moves shows up in the Trash tab too.

## Output layout

Posters are written the way Kometa's `asset_folders` reads them. A show's
posters land together:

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

| Mount | Purpose |
|---|---|
| `/asset_folder` | The Kometa asset folder. Its top-level folders (`Movies`, `TV Shows`, …) are the libraries and the save destinations. Must be writable. |
| `/config` | `config.yml` (optional), plus `asset-monitor/`, which holds the Libraries settings (including the Plex token), the last Plex snapshot and a thumbnail cache. |
| `/trash` | Where Cleanup moves unused folders. Must be outside the asset folder. Without it, Cleanup can review but not move anything. |

Run it as `99:100` (`nobody:users`) on Unraid, so saved posters aren't owned by root.

### Unraid

`unraid/assetory.xml` is a Docker template:

```bash
cp unraid/assetory.xml /boot/config/plugins/dockerMan/templates-user/my-Assetory.xml
```

It then appears under **Docker → Add Container → Template**. If the GHCR
package is private, run `docker login ghcr.io` once with a token that has
`read:packages`, so Unraid can pull the image.

### Without Docker

```bash
python -m venv .venv && ./.venv/bin/pip install -r requirements.txt
ASSET_FOLDER=/path/to/assets CONFIG_PATH=./config/config.yml ./.venv/bin/python main.py
```

## Configuration

Everything has a working default. Plex can be set up entirely from the gear
icon. Environment variables are an alternative, but a value saved in the app
takes priority over them.

| Environment variable | Default | |
|---|---|---|
| `ASSET_FOLDER` | `/asset_folder` | Asset folder. Posters are written here and the Libraries scan it |
| `CONFIG_PATH` | `/config/config.yml` | Optional search settings. `asset-monitor/` is kept next to it |
| `PLEX_URL` | | e.g. `http://192.168.1.10:32400` |
| `PLEX_TOKEN` | | X-Plex-Token |
| `TMDB_API_KEY` | | Optional. Lets you switch the source of truth to TMDb for season lists |
| `SOURCE_OF_TRUTH` | `plex` | `plex` or `tmdb` |
| `SYNC_INTERVAL_MINUTES` | `360` | Plex sync interval. A failed sync is retried after 15 minutes |
| `ASSET_FOLDERS` | | Comma-separated top-level folders to scan. If unset, it scans all of them and the app asks you to choose |
| `THUMB_CLEANUP` | `true` | Daily cleanup of stale cached thumbnails (also a toggle in Settings) |
| `CREATE_ASSET_FOLDERS` | `false` | Create an empty asset folder for every Plex title and collection without one, after each sync (also a toggle in Settings) |
| `TRASH_DIR` | `/trash` | Cleanup's trash folder |
| `TRASH_DAYS` | `30` | How long trashed folders are kept |
| `PORT` | `8080` | Container-side port |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |

`config/config.example.yml` documents `config.yml`. It sets the starting
search category, default destination, folder naming formats and default
poster filters.

### Security

There is no login. Keep Assetory on your LAN or behind an authenticating proxy.
Requests that write (saving, creating folders, Sync, Settings) are refused when
a browser marks them as coming from another site, so a random web page can't
make your browser save into your library. That does not stop someone who can
reach the port directly.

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

Assetory needs no Plex write access. It only reads Plex libraries, collections
and seasons. It never changes anything in Plex, and it writes only into the
asset folder.

## Development

```bash
./.venv/bin/pip install -r requirements-dev.txt
./.venv/bin/python -m pytest
```

The parser tests matter most. They run against real ThePosterDB pages
captured in `tests/fixtures/`, because when the site changes its markup the
scraper fails quietly and only a fixture-backed test notices.
`tests/test_target.py` pins the rules for which posters fill a target folder.

Layout:

| Path | |
|---|---|
| `src/app.py` | The app: home, folders, health, mounting the sources and the Libraries API |
| `src/web.py` | Shared page rendering, toasts and target-folder handling |
| `src/providers/` | Poster sources. `theposterdb/` has the scraper and routes (under `/tpdb`), with templates in `templates/theposterdb/` |
| `src/downloader.py`, `src/naming.py` | Downloads, writes and Radarr-style folder names, shared by every source |
| `src/target.py` | The missing-poster target folder rules |
| `src/assetmon/` | Libraries: Plex sync, asset scan and watcher, its API (mounted at `/assets/api`) and script |
| `templates/home.html`, `static/css/assets.css` | The Libraries page and its styles |
| `static/js/dropdown.js` | The dropdown used for every select |

### Adding a poster source

A source is a package under `src/providers/` exposing a `PROVIDER`. It
contains:

- a router under its own prefix (for example `/mediux`);
- a `search` route that accepts `term`, `section` and the target-folder
  parameters `into`, `lib` and `year`;
- the categories it can search.

The source passes the target through to its save buttons, and saves with
`src.web.resolve_target` and `src.downloader`, so every source writes the
same layout. List it in `PROVIDERS` in `src/providers/__init__.py`. Two
things then follow automatically:

- the label in the top bar becomes a source picker;
- every poster in the Libraries view gets a **Search <source>** button for it.

### Publishing the image

There is no CI. Build and push by hand:

```bash
SHA=$(git rev-parse --short HEAD)
IMG=ghcr.io/sufxgit/assetory
docker build -t "$IMG:latest" -t "$IMG:$SHA" .
docker push "$IMG:latest" && docker push "$IMG:$SHA"
```

## Loading states

Everything that loads data shows a skeleton shaped like what's coming:
- the library list, poster grid and table, and switching library or collection;
- the seasons popup, Cleanup, Activity and Recent activity;
- Settings and the folder picker;
- the search results, a title's posters and sets;
- every poster thumbnail, until its image arrives.

Fast loads skip the skeleton entirely, so it never flickers. Going Back
never restores one. The shimmer stops for people who ask for reduced motion.

## Stack

FastAPI and Jinja2 render every screen; htmx swaps regions and pushes the URL.
[Basecoat](https://github.com/hunvreus/basecoat) supplies components as prebuilt
CSS and [Lucide](https://lucide.dev) the icons, both vendored locally along with
IBM Plex — so there is no build step, no Node, and nothing fetched from a CDN at
runtime. Static URLs carry a version stamp taken from the newest asset's mtime,
because the files ship with an ETag but no `Cache-Control` and a browser holding
a stale stylesheet renders new markup unstyled.

## Support

If Assetory saves you time, you can
[buy me a coffee](https://buymeacoffee.com/sufx). It's appreciated, never
expected.

## Credits

- **gunslingerkw** wrote most of the poster
  search: the ThePosterDB scraper, the search, title and set pages, and the
  saving and folder naming. That work started as posterdb-webui.
- **SuFx** built the Libraries view (formerly Asset Monitor), Cleanup,
  Activity and the merge into one app.

## Licence

Assetory is released under the [MIT licence](LICENSE).

It bundles htmx, Basecoat (with Tailwind CSS), Lucide icons and the IBM Plex
fonts under their own licences; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Posters belong to their uploaders and ThePosterDB. Please be considerate with
request volume.
