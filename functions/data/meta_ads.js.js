// Serves window.PLAY_META_ADS for the "Meta ads" column, read from the META_ADS KV namespace.
// The KV keys ads_IN / ads_US are written by alnicotech/play_store pulse_sync.py on the owner's Mac.
// Runs behind the same Cloudflare Access app as the rest of the site. A missing binding, missing key
// or bad document yields an empty country, and the page shows "no scan" instead of breaking.
const COUNTRIES = ["IN", "US"];
const SCHEMA = "play-pulse-meta-ads/1";

export async function onRequestGet({ env }) {
  const out = {};
  if (env.META_ADS) {
    for (const cc of COUNTRIES) {
      try {
        const doc = await env.META_ADS.get(`ads_${cc}`, "json");
        if (!doc) continue;
        if (doc.schema !== SCHEMA || doc.country !== cc || typeof doc.apps !== "object") {
          out[cc] = { status: "error" };
          continue;
        }
        const byPkg = {};
        for (const [pkg, r] of Object.entries(doc.apps)) {
          if (typeof r.n !== "number" || !r.s) continue;
          byPkg[pkg] = [r.n, r.l7 || 0, r.l30 || 0, r.dc ?? null, r.m || "ST", r.s, !!r.cp, r.q || ""];
        }
        out[cc] = { status: "ok", generated_at: doc.generated_at, run: doc.run ? doc.run.status : null, by_pkg: byPkg };
      } catch (e) {
        out[cc] = { status: "error" };
      }
    }
  }
  return new Response(`window.PLAY_META_ADS = ${JSON.stringify(out)};\n`, {
    headers: {
      "content-type": "application/javascript; charset=utf-8",
      "cache-control": "private, max-age=300",
    },
  });
}
