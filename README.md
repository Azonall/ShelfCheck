# ShelfCheck

ShelfCheck tracks English manga, light novels and anime in one shared library. Mark volumes owned, find gaps, compare UK print prices by ISBN and see upcoming releases for followed series.

**Use on a trusted LAN.** Anyone who can reach the app can edit the collection. Keep port 8092 private. There is no login.

## Install on Unraid

Use [the built-in Docker manager](unraid/README.md) to install and update ShelfCheck from GitHub. The guide includes a command to add the **ShelfCheck** template, steps for moving an existing library and a fallback for private image updates. No plugins are required.

GitHub Actions tests app changes on `main` and publishes `ghcr.io/azonall/shelfcheck:latest`. You choose when to apply the update on Unraid. The template keeps library data in `/mnt/user/appdata/shelfcheck/data` across container replacements.

## Run from source

Use Python 3.9 or newer with pip. From the repository root, run

```sh
python3 -m pip install --no-compile --target vendor -r requirements.txt
python3 -B app.py
```

Open [ShelfCheck](http://127.0.0.1:8092/). On macOS you can also double-click **Start ShelfCheck.command** after installing dependencies. Leave the Terminal window open while using the app.

A fresh checkout includes nine starter series and starts with empty follows, ownership and watched lists. The app uses local artwork in `web/images/` when available. Otherwise, your browser loads the referenced images from their original hosts. Image availability depends on those hosts.

Git ignores the local library in `data/`, downloaded artwork, installed dependencies and deployment archives. Back up your library separately.

## Legacy ZIP and Compose installation

If using a source checkout, install the dependencies as above and run `python3 build_unraid.py` to create **ShelfCheck-Unraid.zip**. The bundle includes any local starter artwork, so keep it private.

1. Unzip **ShelfCheck-Unraid.zip**. Copy its **app** folder into `/mnt/user/appdata/shelfcheck/`. Check that `/mnt/user/appdata/shelfcheck/app/app.py` exists. Keep the folder structure intact.
2. Create `/mnt/user/appdata/shelfcheck/data`. The container runs as UID 99 and GID 100. Allow that user to read the app folder and write the data folder. For example, on a new install, run `install -d -o 99 -g 100 -m 775 /mnt/user/appdata/shelfcheck/data` on Unraid.
3. To carry your Mac library to a **new** installation, copy the contents of the Mac project's **data** folder into the empty Unraid **data** folder before starting. Leave the folder empty for a fresh library. Existing installations should keep their current data folder.
4. In Portainer, select the Unraid environment, open **Stacks → Add stack**, name it **shelfcheck**, paste **compose.yaml** into the web editor and deploy. Alternatively run `docker compose -f compose.yaml up -d` on Unraid from the directory that contains the YAML file. The first start pulls the official Python image.
5. Visit `http://YOUR-UNRAID-IP:8092`. To change the host port, edit the first 8092 in the ports mapping. You can bind it to a specific LAN address by using `192.168.1.20:8092:8092` with your actual server address.

Stop the stack before backing up or restoring the **data** folder. For updates replace only the **app** folder, then restart. Mac and Unraid installations have separate data. There is no automatic sync or migration from earlier SQLite prototypes.

## Use your library

- The home page opens on Alya. **My Library** lists followed series and the rest of the local catalogue. Use **Add series** or press **/** and start typing. Saved matches appear immediately. After two characters, the app also searches Kitsu, with MyAnimeList and AniList for additional matches. Click an **Add** result to follow it and start its UK print check, or **Open** to visit a saved series. You can also move through matches with the arrow keys and select with Enter. **Add manually** keeps the original form available. Online searches send your partial title to the catalogue providers. For new shows, a missing UK listing does not prevent you from tracking the anime.
- Unfollowing retains your records.
- Click a print cover to toggle ownership. Click its tag icon to compare offers. **Mark box set** previews the range. Fractional volumes are optional. **Gaps only** hides upcoming, owned and watched items.
- Anime ticks mark watched seasons. To add a season, use **Series options → Add anime season** and click the matching season. Already added seasons are disabled. Add seasons in order. You can still use an AniList ID through **Use AniList ID**. Dub availability and existing season assignments are curated snapshots. Unknown means unverified.
- **Release Feed** shows the latest UK print release per followed series and format, plus upcoming dates. Use **Check now** to run the daily check early. If a source fails, the last saved rows remain visible. Print updates never write personal records.
- **Settings → Export library as JSON** downloads a readable snapshot. For restore use the full data folder.

## Catalogue and limitations

The starting catalogue has nine series and 232 numbered English print editions. Availability is limited to entries that can be verified by the supported catalogues. The app does not infer missing publication dates, translate Japanese schedules or use e-book release dates. Special editions, reprints, non-numbered titles, punctuation differences, long search result lists and titles with multiple publishers may need checking against the linked source. A new volume appears after UK listing and detection. Upcoming dates can move. No purchases are made.

- [Hachette UK](https://www.hachette.co.uk/) supplies UK publisher data, including the [Alya manga volume 4 listing](https://www.hachette.co.uk/titles/saho-tenamachi/alya-sometimes-hides-her-feelings-in-russian-vol-4-manga/9798855424874/). [VIZ](https://www.viz.com/read/manga/one-piece/all) and [SciFier](https://scifier.com/) help find ISBNs. For those ISBNs, UK print format, imprint and date are checked against [The Portobello Bookshop](https://www.theportobellobookshop.com/9781974771592). English-language ISBN groups and imprints are required. Catalogue searches transmit the title or ISBN to these providers.
- Prices are fetched on demand by print ISBN and cached for 15 minutes. Results show a single copy with UK delivery where possible. [SciFier delivery](https://scifier.com/shipping-and-returns-policies/) is read from the shop. [Rarewaves delivery](https://www.rarewaves.com/pages/faqs) uses the published UK thresholds checked in December 2026. Stock, postage and prices can change. Other shop links are manual ISBN checks. A missing result means a reliable quote was unavailable.
- Artwork, metadata and scores include [AniList](https://anilist.co/anime/162804/), [MyAnimeList](https://myanimelist.net/anime/54744/), [Roshidere](https://roshidere.com/), [the Alya illustration](https://anmosugoi.com/tokidoki-bosotto-alisa-visual-megami/), publisher covers and One Piece season artwork from Wikipedia. See artwork.json for asset URLs. Artwork belongs to its respective creators. Use this collection privately. A missing English cover uses a placeholder. One Piece follows the 22-season arc grouping, using series art where a specific poster is unavailable. New results use available poster and banner art. Print covers are included once English editions are verified. Recommendations draw from the local starter catalogue. No automatic anime episode or dub tracking is performed.
- Print sources, artwork, shopping results and anime imports depend on external sites. Site changes, regional restrictions or rate limits can temporarily reduce coverage. The bundled catalogue and local marks work offline.

## Files and tests

`data/library.json` contains follows, owned ISBNs and watched seasons. `data/catalogue.json` contains release updates and added titles. Writes replace each file atomically. Run a single instance per data folder.

Run `python3 -B -m unittest -v` from the app directory for offline tests. The app uses a Python HTTP server and static HTML, CSS, JavaScript and local assets. Vendor packages can be rebuilt into an empty vendor directory with `python3 -m pip install --no-compile --target vendor -r requirements.txt`. Font and icon licences are in web.
