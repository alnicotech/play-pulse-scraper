# play-pulse-scraper

Nightly pipeline behind the Play Pulse page: Google Play top-free charts (top 200, 60 categories, India + US)
plus per-app details, built into a static page and deployed to Cloudflare Pages behind Cloudflare Access.

This repo is public only so GitHub Actions minutes are free. It holds code, not data:

- The built site is never committed or uploaded as an artifact.
- Run history is carried between runs as an AES-256 encrypted artifact (`PULSE_HISTORY_KEY` secret), kept 3 days.
- The page is served only to signed-in `@alnicotech.com` users.

## Pipeline (`.github/workflows/play-pulse.yml`, 00:00 IST nightly + manual)

restore encrypted history → `pulse/scrape.mjs` → `pulse/prune.py` → `pulse/build.py` → encrypt + upload history → `wrangler pages deploy`

Details, flags and local runs: [`pulse/README.md`](pulse/README.md).

## Secrets

| Secret | Purpose |
|---|---|
| `CLOUDFLARE_API_TOKEN` | Pages: Edit, Access: Apps and Policies: Edit (expires 2027-11-20) |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account |
| `PULSE_HISTORY_KEY` | Encrypts the history artifact. If lost, set a new one; the next run re-seeds from `pulse/seed/` |

`pulse/site/` (index.html, app.js, styles.css) is the Play Pulse frontend by Rahul Kumar (https://github.com/rhlKumar/play_store), used here with his permission (confirmed 2026-11-21).
