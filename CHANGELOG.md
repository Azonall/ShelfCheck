# ShelfCheck release notes

## v1.5.0 — Physical bookshelf (unreleased)

- Open My Library straight onto your collection. Switch between numbered Bookshelf, Gallery and List views. The browser remembers your choice.
- See green ticks for owned volumes and track reading separately. “Collected” means you own all currently counted volumes in the visible formats. Future volumes only count once owned.
- Jump to the next missing volume in each format, resume reading or use the arrow keys to browse spines. Compact headers leave more room for books on phones.

### Upgrade and verification

Keep your existing SQLite mount and password. Refresh open tabs after upgrading. No database migration is required.

All 57 unit tests passed. Chromium checks covered widths from 320 to 1280 pixels, including a 105-volume manga shelf with light novels alongside it. The local container passed restart and persistence checks using a temporary Docker volume and the host CA for dependency installation. Physical phones and a live Unraid installation remain untested.

## v1.4.1 — Collection reliability and cover colours

- Count a volume once on the shelf when several print editions exist. Keep unverified ownership until you confirm the ISBN on your copy. Removing one edition preserves other explicitly owned editions.
- Show a green tick on every owned volume, including numbered spaces with no verified ISBN.
- Protect saved prices, cover overrides and reading progress when two tabs edit a book. Conflicting edits prompt a refresh.
- Pause deal checks and notifications for removed series. Restoring the series resumes its alerts.
- Use the book cover as a colourful backdrop beside a light reading surface. Separate titles from artwork on narrow screens, increase button spacing and hide empty dashboard sections.

### Upgrade and verification

Keep the existing SQLite data mount and password. Refresh open browser tabs after upgrading. No database migration or new service is required.

All 57 automated tests passed locally and inside Docker. Chromium regression checks passed at 320, 375, 750 and 1280 pixels. A local Docker restart test verified persistence using a temporary volume. The test build used the host CA bundle for dependency installation. Physical phones and live notification delivery were not tested.

## v1.4.0

- Added a library dashboard, guided shelf setup and previewed CSV imports.
- Added household readers, reading statuses, spending records, partial completion costs and shareable wishlists.
- Added opt-in release and deal notifications via SMTP and ntfy. Configure server variables before enabling delivery.
- Added an optional read-only offline shopping list for HTTPS or localhost. Refresh the saved copy manually.
- Fixed legacy cover URL resolution and retries for broken book images. Added shared HTTPS artwork overrides for volumes without verified editions.

Keep the existing SQLite data mount and household password. Back up before updating. No notification service is enabled by default.

All 54 tests passed. Chromium checks covered desktop and narrow layouts, failed cover requests and offline reloads. A local Docker smoke test covered persistence across restart. Physical phone installation and live notification delivery remain unverified.

## v1.3.0

### Upgrade required

Set `SHELFCHECK_PASSWORD` before starting ShelfCheck. Sign in as `shelfcheck`. Existing Unraid installations need the new environment variable. Without a password the app stays locked. Use HTTPS for remote access and keep the backend port private.

### Shelf and library

- Mark unverified volumes owned individually or in bulk. Ownership carries over when the edition is verified.
- Include unverified volumes in totals and adjust missing volume counts from Series options.
- Search saved ISBNs or scan a barcode. Confirm new UK print editions before adding them.
- Sort the library by title, recently added or nearly complete. Remove a series with undo while retaining ownership and watch records.

### Search and browsing

- Show saved pages immediately and limit waits for online searches and shop prices.
- Open Deals on verified discounts and limit recent releases to 90 days.
- Expand descriptions with Read more.

### Verification and limitations

All 49 automated tests passed. Browser checks passed at 375 and 1280 pixels. Barcode scanning used a simulated camera. Physical phone testing is pending. Camera scanning requires a compatible browser over HTTPS or localhost. Manual ISBN entry remains available. Amazon Creators remains disabled.
