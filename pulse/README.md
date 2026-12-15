# Play Pulse

Our own scraper and builder for the Play India / US chart page (`rhlkumar.github.io/play_store`). The frontend
(`index.html`, `app.js`, `styles.css`) is reused unchanged; this produces `data/payload.js`,
`data/payload_us.js` and `data/desc/{a..z}.js` in the same format.

## Run

```bash
# 1. Scrape (Node 22+, google-play-scraper already in package.json)
node pulse/scrape.mjs --country all                      # or --country in|us
node pulse/scrape.mjs --country in --limit-categories 3  # test run, first 3 categories only
#    flags: --country in|us|all (default all), --limit-categories N, --out DIR (default pulse/out)

# 2. Seed history from the reference snapshots (once, optional, enables week/month comparisons)
python3 pulse/import_seed.py --his-data PATH/TO/play_store/data --history pulse/out

# 3. Build payloads (stdlib Python 3)
python3 pulse/build.py --history pulse/out --out pulse/build

# 4. Check against the reference data
python3 pulse/check_schema.py pulse/build/data PATH/TO/play_store/data
```

Copy `index.html`, `app.js`, `styles.css` next to `pulse/build/data/` to view the page.

## Layout

| Path | What |
|---|---|
| `scrape.mjs` | Top-free charts (200 per category) and app details per country |
| `categories.json` | `{IN: [...], US: [...]}` category lists (id, label, group) |
| `build.py` | History runs to payload files |
| `import_seed.py` | Converts the reference snapshots into seed history runs |
| `check_schema.py` | Compares output shape and types with the reference payload |
| `out/` | Scrape output, gitignored: `out/<CC>/<YYYY-MM-DD>.json.gz` |
| `build/` | Builder output, gitignored |

## Notes

- Scrape date is the Asia/Kolkata date at run start. Exit code 1 only when a country got zero charts.
- Apps are only written to `apps[]` when a run captured their details. Seed runs have installs but no details.

## Meta ads column

`functions/data/meta_ads.js.js` (a Cloudflare Pages Function, deployed with the site from the repo root) serves
`data/meta_ads.js` from the `META_ADS` KV namespace (`play-pulse-meta-ads`, bound to the Pages project for
production and preview). The keys `ads_IN` / `ads_US` are written by `pulse_sync.py` in alnicotech/play_store on
the owner's Mac (Facebook blocks datacenter IPs, so the ad scan cannot run in Actions). No ad data is committed here.

- Missing binding, missing key or a bad document: the column shows "no scan"; nothing else on the page changes.
- Freshness is computed in the browser: ≤8 days normal, 9–14 days greyed, older shows "last scanned <date>" and
  is left out of the Meta ads filters.
- Counts are a floor (one brand-word search, 200-ad cap shown as "200+").
