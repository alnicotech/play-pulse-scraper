// Play Pulse scraper: daily top-free charts (200 per category) and per-app details, per country.
// Writes <out>/<CC>/<YYYY-MM-DD>.json.gz (date = Asia/Kolkata date at run start). Exit 1 only if a country got zero charts.
import gplay from 'google-play-scraper';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CHART_DEPTH = 200;
const CONCURRENCY = Number(process.env.PULSE_CONCURRENCY) || 8;
const PAUSE_MS = 300;
const MAX_ATTEMPTS = 4;
const LANG = 'en';
const COUNTRIES = ['in', 'us'];

function parseArgs(argv) {
  const opts = { country: 'all', limitCategories: null, out: path.join(HERE, 'out') };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--country') opts.country = argv[++i];
    else if (a === '--limit-categories') opts.limitCategories = Number(argv[++i]);
    else if (a === '--out') opts.out = path.resolve(argv[++i]);
    else throw new Error(`unknown flag ${a}`);
  }
  if (!['in', 'us', 'all'].includes(opts.country)) throw new Error('--country must be in|us|all');
  if (opts.limitCategories !== null && !(opts.limitCategories > 0)) throw new Error('--limit-categories must be > 0');
  return opts;
}

// The library rejects the FAMILY_* ids; register any category id it does not know.
function registerCategories(ids) {
  for (const id of ids) {
    if (!(id in gplay.category)) Object.defineProperty(gplay.category, id, { value: id, enumerable: true });
  }
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function withRetry(fn) {
  for (let attempt = 1; ; attempt++) {
    try { return await fn(); }
    catch (e) {
      if (attempt >= MAX_ATTEMPTS || /404/.test(e.message)) throw e;
      await sleep(1500 * 2 ** attempt + Math.random() * 500);
    }
  }
}

async function pool(items, worker) {
  const queue = [...items], failed = [];
  await Promise.all(Array.from({ length: CONCURRENCY }, async () => {
    while (queue.length) {
      const item = queue.shift();
      try { await worker(item); } catch { failed.push(item); }
      await sleep(PAUSE_MS);
    }
  }));
  return failed;
}

// Runs a worker over items, then one more pass over whatever failed. Returns the final failures.
async function passWithRetry(items, worker) {
  const failed = await pool(items, worker);
  return failed.length ? pool(failed, worker) : failed;
}

function kolkataDate(d) {
  return d.toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });
}

function pickDetails(a) {
  return {
    title: a.title,
    developer: a.developer,
    genre: a.genre,
    genreId: a.genreId,
    minInstalls: a.minInstalls,
    maxInstalls: a.maxInstalls,
    score: a.score,
    ratings: a.ratings,
    reviews: a.reviews,
    histogram: a.histogram,
    released: a.released,
    updated: a.updated,
    price: a.price,
    currency: a.currency,
    IAPRange: a.IAPRange,
    adSupported: a.adSupported,
    contentRating: a.contentRating,
    screenshots: Array.isArray(a.screenshots) ? a.screenshots.length : 0,
    icon: a.icon,
    developerEmail: a.developerEmail,
    developerWebsite: a.developerWebsite,
    summary: a.summary,
    description: a.description,
    descriptionHTML: a.descriptionHTML,
  };
}

async function scrapeCountry(country, categories, outDir, dateStr) {
  const cc = country.toUpperCase();
  const started = new Date().toISOString();
  const charts = {};
  const chartFailures = [];
  const chartWorker = async cat => {
    const rows = await withRetry(() => gplay.list({
      collection: gplay.collection.TOP_FREE, category: cat, country, lang: LANG, num: CHART_DEPTH,
    }));
    charts[cat] = rows.map(r => r.appId);
  };
  const chartsFailed = await passWithRetry(categories, chartWorker);
  for (const f of chartsFailed) chartFailures.push(f);

  const okCharts = Object.keys(charts);
  const appIds = [...new Set(okCharts.flatMap(c => charts[c]))];
  const details = {};
  const appWorker = async appId => {
    const a = await withRetry(() => gplay.app({ appId, country, lang: LANG }));
    details[appId] = pickDetails(a);
  };
  const appsFailed = await passWithRetry(appIds, appWorker);

  const totalEntries = okCharts.reduce((n, c) => n + charts[c].length, 0);
  const run = {
    run_id: dateStr,
    started_at: started,
    finished_at: new Date().toISOString(),
    total_entries: totalEntries,
    unique_apps: appIds.length,
    categories_count: okCharts.length,
    charts_failed: chartsFailed.length,
    apps_failed: appsFailed.length,
  };
  const body = { run, charts, details };
  const dir = path.join(outDir, cc);
  fs.mkdirSync(dir, { recursive: true });
  const file = path.join(dir, `${dateStr}.json.gz`);
  const tmp = `${file}.${randomUUID()}.tmp`;
  fs.writeFileSync(tmp, zlib.gzipSync(JSON.stringify(body)));
  fs.renameSync(tmp, file);
  console.log(`${cc} ${dateStr}: charts ${okCharts.length}/${categories.length} (failed ${chartsFailed.length}), `
    + `entries ${totalEntries}, apps ${appIds.length} (details failed ${appsFailed.length}) -> ${file}`);
  return okCharts.length;
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  // Category ids are the same for both countries; the IN list sets the scrape order.
  const all = JSON.parse(fs.readFileSync(path.join(HERE, 'categories.json'), 'utf8')).IN.map(c => c.id);
  const categories = opts.limitCategories ? all.slice(0, opts.limitCategories) : all;
  registerCategories(categories);
  const dateStr = kolkataDate(new Date());
  const countries = opts.country === 'all' ? COUNTRIES : [opts.country];
  let anyFailed = false;
  for (const country of countries) {
    const ok = await scrapeCountry(country, categories, opts.out, dateStr);
    if (ok === 0) anyFailed = true;
  }
  process.exit(anyFailed ? 1 : 0);
}

main().catch(e => { console.error(e); process.exit(1); });
