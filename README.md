# ShelfCheck

<p align="center"><img src="brand/logo-horizontal.png" alt="ShelfCheck logo" width="420"></p>

ShelfCheck is a personal shelf tracker for English manga, light novels and anime. It shows which UK print volumes you own, which are missing, which anime seasons you have watched, and when new volumes are released. It also compares UK print prices by ISBN.

Choose Bookshelf, Gallery or List in My Library or on a series page. Green ticks mean you own the physical volume. Reading progress is separate. Choose **Next missing** to jump to the first gap in that format.

## Required household login

Set **SHELFCHECK_PASSWORD** to a long unique password before starting the server. Sign in with username **shelfcheck** in the browser prompt. Everyone with the password shares one shelf. Without it configured the server refuses access. Only the health probe is public.

For Docker pass **-e SHELFCHECK_PASSWORD** from a securely populated environment. On Unraid set Household password (add the variable manually for existing containers). Restart after changes. The Mac launcher prompts at startup if unset. Use HTTPS with a rate-limited reverse proxy for remote access. Basic authentication requires transport encryption. Keep the backend port private.

## Print editions

The shelf counts each volume number once per format. If a volume has multiple editions, open the cover and compare the listed ISBNs with the number printed on your copy. **Confirm this edition** links the existing ownership record to that print ISBN. Use the edition buttons to manage additional copies by ISBN. Spending, reading progress and custom artwork remain shared by volume number.

Removing a series pauses its price alerts. Restoring the series resumes them. When two tabs change the same field, refresh and reopen the volume before retrying a conflicting save.

## Household tools

- **My Library** includes upcoming releases, series with one to three books left and recently verified deals. Use **Quick setup** to enter a new series and how far you own it. **Check this series** looks for print editions after setup.
- **CSV import** accepts a UTF-8 spreadsheet with header `title,format,volumes,owned`. For example `Sample Series,manga,12,6` creates 12 numbered spaces and marks volumes 1–6 owned. Use `novel` for light novels. Preview before adding. Each batch supports 100 new titles and 5,000 volumes total. Existing titles are left alone. Remove duplicate rows before importing.
- **Readers & notifications** switches reader on this browser. Everyone with the household password can switch readers. Reading lists are separate. Ownership, watching, costs, cover overrides and alerts are shared. See the [Unraid guide](unraid/README.md) for SMTP and ntfy configuration.
- Open a book → **Reading, cost & cover** to set Wanted, Preordered, Reading or Read, record pounds spent or supply a trusted HTTPS cover URL. Clear the URL to restore automatic artwork. Status and price entries use series, format and volume number across editions. Marking owned hides that volume from **My wishlist**. Share or copy the list as text without giving anyone library access.
- Recorded spending includes all entered amounts. Shelf estimates only include missing books with recent in-stock prices, before delivery. They are not valuations.
- JSON backups include reader names, statuses, amounts and cover URLs. Treat exports as private. Imports retain existing notes on conflicts. Notification credentials and subscriptions stay local.

### Offline shopping

On HTTPS or localhost, choose **Settings → Offline access → Save on this device**. Open the shopping list and add that page to your phone’s home screen. Search titles and ISBNs or toggle **Missing only**. This manual snapshot contains followed books in enabled formats, ownership and the current reader’s status. It excludes covers, credentials, costs and live prices. Save again before shopping. Anyone using that browser can access this copy without signing in. On a shared device delete it in Offline access and close any open list tabs. Browser storage cleanup may remove it.

## Scanning books

Use **Add series → Scan barcode** in an HTTPS or localhost browser with camera access and EAN-13 BarcodeDetector support. Frames stay on the device. Alternatively enter a 13-digit ISBN, with or without hyphens. Saved books open from the results. For new books select a format, verify the UK match and confirm before adding. Ownership is a separate action.

## What it does

- **My Library:** your followed series and saved titles. Search or add series with **/** or **Add series**.
- **Series pages:** shelves of print covers for each format (manga, light novels), with an anime shelf for seasons. Each cover shows whether you own it, it's missing, or it's upcoming.
- **Ownership tracking:** open a cover for the synopsis, edition and prices. Use the separate status button to mark it owned or missing. **Gaps only** shows what you still need. **Mark several owned** marks a range of volumes at once.
- **Anime tracking:** mark seasons as watched, and see whether each season has an English dub.
- **Release Feed:** the latest UK print release for each followed series, plus upcoming dates. You can mark released volumes owned from here.
- **Price comparison:** the tag icon checks a single copy's UK price across shops, with delivery where it can be confirmed.
- **Export:** **Settings → Export library as JSON** downloads a snapshot of your library.

## Household profile

On first use choose Light Novels, Manga, Anime or any combination. **Settings → Household profile & sources** changes the shared choices. Per-device switches can hide more formats. Existing records remain in the library.

- Kitsu supports title search and episode summaries. AniList and MyAnimeList supply anime metadata. Jikan supplements episode titles when a MyAnimeList ID is available.
- UK print catalogues verify candidate ISBNs, formats and dates. Open Library can find older editions. Google Books uses a Google Cloud API key with the Books API enabled. ISBNdb requires a subscription key. These additional catalogues supply candidates for verification. UK price comparison can be switched off separately.
- Public sources have request limits. Account quotas depend on the provider. Restrict a Google key to the Books API. Enter keys over HTTPS or on loopback. A saved key indicates local storage only.
- The server stores the profile and keys as plaintext in the owner-only file `providers.json` inside the data directory. Protect that directory and any full backups. Library JSON exports exclude this file. Anyone with access to the shared app can change preferences, replace keys and use their quota. Remove a key in its source row and save to delete it.

## Using the app

In **Settings → Show formats on this device**, switch Light Novels, Manga and Anime on or off. Each browser remembers its preferences. Hiding a format preserves your library records. Expand **Show**, **Specials**, **Films** or **Spin-offs** under Anime to browse available entries.

When later volumes are available, gaps in the numbering appear as **Edition unverified**. These count towards the shelf total and can be marked owned individually or in bulk. Ownership follows the series, format and number when an ISBN is verified later. Unverified numbers have no prices or release dates. **Series options → Set volume count** fills in missing numbers even when no edition is known. The initial numbering hints for Railgun, Quintuplets, Highschool of the Dead and Seraph of the End are editable. **Remove from library** hides a series and preserves records. Undo immediately or search to follow again. Use **Check this series** beneath the shelf to retry. After a version update ShelfCheck automatically rechecks followed print series with gaps or no editions. Large gaps are checked in batches of 32 per refresh.

1. **Follow a series.** Search with **/**, click **Add** on a result, and the app adds it to My Library and starts checking its UK print editions. Use **Open** for a series you already have.
2. **Track volumes.** On a series page, use **Mark owned** beneath a released cover. Click **Owned** to mark it missing. If you already have a book listed as upcoming, open its detail panel to mark it owned. Bulk actions skip upcoming books.
3. **Fill gaps.** Turn on **Gaps only** to see what you still need. Use the tag icon on any volume to compare prices.
4. **Bulk-add a box set.** Choose **Mark several owned**, pick a format and a volume range, and confirm. Fractional volumes are optional.
5. **Check releases.** Open **Release Feed** to see new and upcoming volumes for followed series. Use **Check now** to run the daily check early. If a source fails, the last saved rows remain visible.
6. **Track anime.** Click a season to mark it watched. To add a season, use **Series options → Add anime season** and pick the matching season. Add seasons in order.
7. **Unfollow without losing data.** Unfollowing a series keeps your ownership and watch records.

Opening a series refreshes AniList relationships and recommendations in the background. ShelfCheck groups directly linked anime by format and keeps existing watch IDs. Recommendations only start a search. Dub languages come from credited voice roles or a saved English dub selection. A Japanese broadcast date does not establish UK availability or a dub date.

## Installing

### Unraid (recommended)

Install and update ShelfCheck from the built-in Docker manager. The [Unraid guide](unraid/README.md) has the command to add the **ShelfCheck** template and steps for moving an existing library. No plugins are required.

Every image is tested before it is published to `ghcr.io/azonall/shelfcheck`, with these tags:

- `latest`: the current release, built from `main`.
- `develop`: the next release in progress, built from `develop`.
- `X.Y.Z`: a fixed release, built from a `vX.Y.Z` tag. Use it to pin a version.

Unraid applies an update when you choose it. Use the `develop` tag only for testing, since it may change without notice. The template keeps your library in `/mnt/user/appdata/shelfcheck/data` across container updates.

### From source (macOS or Linux)

Requires Python 3.9 or newer. From the project folder:

```sh
python3 -m pip install --no-compile --target vendor -r requirements.txt
export SHELFCHECK_PASSWORD="$(python3 -c 'import getpass; print(getpass.getpass("Household password: "))')"
python3 -B app.py
```

Open <http://127.0.0.1:8092/>. On macOS you can also double-click **Start ShelfCheck.command** after installing the dependencies. Leave the Terminal window open while you use the app.

## Your data

Your collection lives in one SQLite database, `shelfcheck.sqlite3`, inside the data folder (`/data` in Docker, `data/` when run from source). Household source settings are stored separately as described above.

- **Fresh installs start empty.** The app ships no series, no catalogue and no personal data.
- **Updates keep your data.** The data folder is separate from the app, so replacing the app never touches it. When a new version changes the database schema, the app first saves a copy of the database to `backups/`, then migrates.
- **Existing libraries migrate automatically.** If the folder has the old `library.json` and `catalogue.json`, the first start copies both to `backups/pre-import-…/`, imports them into the database, and leaves the originals in place.
- **Backups:** a copy of the database is saved once a day to `backups/daily-…sqlite3`. The last 14 are kept.

### Export and import

- **Settings → Export library (JSON backup)** downloads everything: series, follows, owned volumes and watched seasons.
- **Settings → Import library from JSON** merges an export into your library. It adds missing series and combines your follows, owned volumes and watched seasons. It never removes anything. A series with the same title and format as one you already have is treated as the same series: your copy is kept and the imported follows and watched seasons attach to it. A copy of the database is saved before each import.

### Restoring a backup

Stop the app, then replace `shelfcheck.sqlite3` in the data folder with a copy from `backups/`. Delete any `shelfcheck.sqlite3-wal` and `shelfcheck.sqlite3-shm` files next to it first. Start the app again.

Run only one instance per data folder. Git and Docker builds exclude the data folder, databases and backups.

## What it connects to

ShelfCheck makes outgoing requests only when it needs them:

- **Search:** your partial title is sent to Kitsu, MyAnimeList and AniList to find series.
- **Release checks:** the daily check and **Check now** read publisher and shop listings for followed series.
- **Prices:** a price check queries UK shops by ISBN. Results are cached for 15 minutes.
- **Artwork:** covers and banners load from their original hosts.

The app doesn't log in to any service and doesn't buy anything. Stock, postage and prices can change. Confirm them at checkout.

## Catalogue and data sources

Series are added by searching or by importing a backup. Only numbered English print editions that the supported UK catalogues can verify are listed.

- **Publishers:** [Hachette UK](https://www.hachette.co.uk/) provides UK publisher data. [VIZ](https://www.viz.com/read/manga/one-piece/all) and [SciFier](https://scifier.com/) help find ISBNs. UK print format, imprint and date are checked against [The Portobello Bookshop](https://www.theportobellobookshop.com/).
- **Shops:** [SciFier](https://scifier.com/) and [Rarewaves](https://www.rarewaves.com/) are used for prices. Delivery thresholds come from their published policies.
- **Series metadata and artwork:** [AniList](https://anilist.co/), [MyAnimeList](https://myanimelist.net/), [Roshidere](https://roshidere.com/) and publisher covers. One Piece season artwork comes from Wikipedia.

Artwork belongs to its creators. Use this collection privately. [`legacy/artwork.json`](legacy/artwork.json) maps the artwork references in libraries from before the SQLite release. It is used only for that one-time import.

## Limitations

- Only numbered English print editions are tracked. The app doesn't use e-book dates, translate Japanese schedules or infer publication dates that aren't listed.
- Special editions, reprints, non-numbered titles and series with several publishers may need checking against the linked source.
- Upcoming dates can move. A new volume appears after its UK listing is detected.
- Episode listings and cast credits depend on AniList and Kitsu coverage.
- Price and release coverage depends on outside sites. Site changes, regional limits or rate limits can reduce it. Your local library still works offline.

## Force recheck

Use **Series options → Force recheck** for print gaps and anime announcements. Open a volume, unverified slot, film or season for an item-only check. The latest manual report for that target lists the check time, changes and source issues. A recheck preserves ownership and watch status.

## Missing Books & Deals

Open **Deals** to browse unowned print editions across saved series. **Check missing prices** checks the list while the page is open. Prices expire after 15 minutes. Discount labels use a retailer's reference price for the same ISBN, before delivery. Shelf order is independent of commission.

**Alert me on deals** enables an in-app alert for that ISBN. The server checks subscribed UK shop prices every ten minutes using its 15-minute cache. Look for the indicator on Deals. **Stop price alerts** or marking the book Owned removes the subscription. Alert preferences and check reports are stored in the existing SQLite settings table and excluded from library JSON exports.

Amazon UK checkout uses single-book links. Without credentials the button searches by ISBN. For approved UK Associates installations, set the server environment variable `AMAZON_UK_TAG` to enable tagged links and disclosure. The Creators API integration is paused in the backend, even when credentials are present. Background alerts use non-Amazon retailers only. [Amazon Creators API eligibility](https://affiliate-program.amazon.co.uk/creatorsapi/docs/en-us/introduction)

## Application updates

Settings shows the installed version and checks the public GitHub `main` branch for a newer version. **Check for updates** repeats the check. Install updates through your Docker manager or update your source checkout.

For each release, bump `VERSION` (major.minor.patch) in the same change as the release. Use the matching `vX.Y.Z` tag for a pinned image.

## Development

Browser Performance measures include `Series page`, `Volume detail`, `Season detail` and `Retailer lookup`. The first three measure synchronous rendering. The server logs individual retailer durations on price cache misses. Detail responses are cached locally in the browser for 15 minutes and displayed during refresh.

Run the offline tests from the project folder:

```sh
python3 -B -m unittest -v
```

The project layout:

- `app.py`: HTTP server and API.
- `sources.py`: release, search and price lookups.
- `web/`: the single-page interface (HTML, CSS, JavaScript) and icons. Font and icon licences are included.
- `store.py`: the SQLite database, migrations, backups, import and export.
- `legacy/artwork.json`: artwork references used only to convert libraries from before the SQLite release.
- `unraid/`: the Unraid template and its install guide.
- `test_app.py` and `unraid/test-container.sh`: tests run in CI before each image is published.
- `Dockerfile` and `.github/workflows/container.yml`: build and publish the container image.
