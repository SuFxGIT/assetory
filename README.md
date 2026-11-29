<p align="center">
  <img src="static/logo.svg" width="96" alt="Assetory logo">
</p>

<h1 align="center">Assetory</h1>

<p align="center">
  See which posters your Plex libraries are missing, then fill or replace them from ThePosterDB in two clicks.
</p>

<p align="center">
  <a href="https://buymeacoffee.com/sufx"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy me a coffee" height="48"></a>
</p>

<p align="center">
  <img src="docs/screenshots/missing.jpg" alt="Assetory showing a TV library, missing posters first" width="900">
</p>

## What it does

Assetory keeps your [Kometa](https://kometa.wiki) asset folder complete.

- **See what's missing.** Every Plex library and collection, with the posters
  and season posters that are actually in your asset folder. A red dot means
  missing.
- **Fix it in two clicks.** Click any poster to search
  [ThePosterDB](https://theposterdb.com) for it, then save the one you like. It
  lands in the exact folder Kometa reads.
- **Replace posters you don't like.** The same click works on posters you
  already have.
- **Keep the folder tidy.** Cleanup finds folders nothing uses, and posters
  sitting in the wrong folder. Everything goes to a trash you can restore from.
- **See what happened.** Activity lists every poster saved, folder created and
  cleanup done.

## Screenshots

| | |
|---|---|
| <img src="docs/screenshots/libraries.jpg" alt="Libraries"> | <img src="docs/screenshots/collections.jpg" alt="Collections"> |
| **Libraries.** Posters from your asset folder, green or red dot | **Collections.** Every collection poster in a library |
| <img src="docs/screenshots/search.jpg" alt="Search"> | <img src="docs/screenshots/posters.jpg" alt="Posters"> |
| **Search.** Opened from a missing poster, saving into its folder | **Posters.** Pick one and save |
| <img src="docs/screenshots/set.jpg" alt="Set"> | <img src="docs/screenshots/seasons.jpg" alt="Seasons"> |
| **Sets.** Save a whole set, or skip the cover | **Seasons.** Every season poster of a show |
| <img src="docs/screenshots/cleanup.jpg" alt="Cleanup"> | <img src="docs/screenshots/activity.jpg" alt="Activity"> |
| **Cleanup.** Review unused or misplaced folders | **Activity.** Everything Assetory did, with the files |

<p align="center">
  <img src="docs/screenshots/mobile.jpg" alt="Phone layout" width="260">
</p>

## Install

### Docker Compose

```yaml
services:
  assetory:
    image: ghcr.io/sufxgit/assetory:latest
    container_name: assetory
    user: "99:100"
    ports:
      - "8688:8080"
    volumes:
      - /mnt/user/posters/assets:/asset_folder   # your Kometa asset folder
      - /mnt/user/posters/.asset-trash:/trash    # Cleanup's trash, outside the asset folder
      - /mnt/user/appdata/assetory:/config       # settings and activity log
    environment:
      - TZ=Etc/UTC
    restart: unless-stopped
```

Change the paths on the left to yours, then run `docker compose up -d` and
open `http://<your-server>:8688`. The same file is in the repo as
[`docker-compose.yml`](docker-compose.yml).

### Unraid

Copy the template, then add it from **Docker → Add Container → Template**:

```bash
cp unraid/assetory.xml /boot/config/plugins/dockerMan/templates-user/my-Assetory.xml
```

### Folders

| Container path | What to map it to |
|---|---|
| `/asset_folder` | Your Kometa asset folder. Must be writable. |
| `/trash` | Any empty folder **outside** the asset folder. Kometa searches several levels deep, so a trash inside it would still be read. |
| `/config` | Assetory's settings, Plex snapshot, thumbnail cache and activity log. |

Run it as `99:100` on Unraid, so saved posters belong to `nobody:users`.

## First run

1. Open Assetory and click the **gear icon**.
2. Enter your **Plex URL** and **Plex token**, then **Save**. It syncs with Plex.
3. Click **Choose folders…** and tick the asset folders Assetory should manage,
   like `Movies` and `TV Shows`. Only ticked folders are ever touched.
4. Optional: turn on **Create missing asset folders** to get an empty folder for
   every title and collection that has none, like Kometa's
   `create_asset_folders`.

## Using it

- **Fill or replace a poster.** Hover a poster and click **Search ThePosterDB**.
  The search opens in the right category, and an amber bar shows the folder the
  poster will be saved to. Pick a poster or a whole set and save.
- **Shows.** Click the season bar under a show (`2 / 3`) to see its season
  posters.
- **Collections.** Switch a library to **Collections** to see only collection
  posters.
- **Cleanup.** In the sidebar under Housekeeping. Review the list, then
  **Clean up**. Folders go to the trash for 30 days, and **Undo** or the
  **Trash** tab brings them back.
- **Activity.** The last few actions are always at the bottom of the sidebar.
  **View all** opens the full list.

## Settings

Everything can be set in the app. Environment variables also work, but a value
saved in the app wins.

| Variable | Default | |
|---|---|---|
| `PLEX_URL` | | For example `http://192.168.1.10:32400` |
| `PLEX_TOKEN` | | Your X-Plex-Token |
| `TMDB_API_KEY` | | Optional, for complete season lists from TMDb |
| `SYNC_INTERVAL_MINUTES` | `360` | How often to sync with Plex |
| `ASSET_FOLDERS` | | Comma separated folders to manage, if you'd rather not tick them in the app |
| `CREATE_ASSET_FOLDERS` | `false` | Create an empty folder for every title and collection without one |
| `THUMB_CLEANUP` | `true` | Remove old cached thumbnails once a day |
| `TRASH_DAYS` | `30` | How long Cleanup keeps trashed folders |
| `TZ` | | Your timezone, for times in the logs |

`config.yml` in `/config` sets defaults for the poster search, like the
starting category and filters. See
[`config/config.example.yml`](config/config.example.yml).

## Good to know

- **Collection folder names.** Kometa removes characters like `:` from a
  collection's name before looking for its folder. So `Mission: Impossible` is
  read from `Mission Impossible`, and `Before...` from `Before`. Assetory
  follows the same rule, and Cleanup offers to move posters from a look-alike
  folder into the right one.
- **No login.** Keep Assetory on your home network or behind a proxy with a
  login. Requests from other websites can't save or delete anything.
- **Plex is read only.** Assetory never changes anything in Plex. It only
  writes to the asset folder, the trash and its own config folder.

## Support

If Assetory saves you time, you can
[buy me a coffee](https://buymeacoffee.com/sufx). It's appreciated, never
expected.

## Credits

- **gunslingerkw** wrote most of the poster search: the ThePosterDB scraper,
  the search, title and set pages, and the saving and folder naming. It
  started as posterdb-webui.
- **SuFx** built the Libraries view (formerly Asset Monitor), Cleanup,
  Activity and the merge into one app.

Developer notes are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## Licence

[MIT](LICENSE). Bundled libraries keep their own licences, see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Posters belong to their
uploaders and ThePosterDB, so please go easy on request volume.
