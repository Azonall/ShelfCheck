# ShelfCheck release notes

## v1.4.0 (unreleased)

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
