#!/usr/bin/env python3
"""Play Pulse builder: turns daily scrape runs into the payload files Rhlkumar's play_store frontend loads.

Input:  --history DIR   with DIR/<CC>/<YYYY-MM-DD>.json.gz (scrape.mjs output, or import_seed.py output)
Output: --out DIR       writes DIR/data/payload.js, DIR/data/payload_us.js, DIR/data/desc/{a..z}.js
Stdlib only. Usage: python3 pulse/build.py --history pulse/out --out pulse/build
"""
import argparse
import glob
import gzip
import json
import os
import string
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
KOLKATA = ZoneInfo("Asia/Kolkata")
COUNTRIES = ("IN", "US")
SNAPSHOT_WINDOW_DAYS = 7
MONTH_TARGET_DAYS = 30
COMPARISONS = (
    ("yesterday", "Compared with Yesterday", 1),
    ("week", "Compared with Last Week", 7),
    ("month", "Compared with Last Month", 30),
)
# Install growth window (days before the app's reference run, see install_change): the run nearest
# 14 days back, within 11-21, to the run nearest 7 days back, within 5-10. A tie takes the wider span.
GROWTH_START_TARGET, GROWTH_START_RANGE = 14, (11, 21)
GROWTH_END_TARGET, GROWTH_END_RANGE = 7, (5, 10)
# Without both ends: reference run against the run nearest 7 days back, within 1-14, older on a tie.
FALLBACK_TARGET, FALLBACK_RANGE = 7, (1, 14)
# Without any base run: installs since release, for apps released at most this many days before the reference run.
AGE_RULE_MAX_DAYS = 7
# Peak 1d delta: largest gain between two consecutive daily runs whose later day is at most this many days back.
PEAK_WINDOW_DAYS = 15
# Play minInstalls buckets -> Indian labels (exact match on minInstalls).
INSTALL_LABELS = [
    (0, "0+"), (1, "1+"), (5, "5+"), (10, "10+"), (50, "50+"), (100, "100+"), (500, "500+"),
    (1_000, "1K+"), (5_000, "5K+"), (10_000, "10K+"), (50_000, "50K+"),
    (100_000, "1L+"), (500_000, "5L+"), (1_000_000, "10L+"), (5_000_000, "50L+"),
    (10_000_000, "1Cr+"), (50_000_000, "5Cr+"), (100_000_000, "10Cr+"), (500_000_000, "50Cr+"),
    (1_000_000_000, "100Cr+"), (5_000_000_000, "500Cr+"), (10_000_000_000, "1000Cr+"),
]
EDUCATION_IDS = {"EDUCATION", "GAME_EDUCATIONAL", "FAMILY_EDUCATION"}
EDUCATION_LABELS = {"Education", "Educational"}
# Package-name segments skipped when choosing the description shard letter.
GENERIC_PACKAGE_SEGMENTS = {"com", "org", "net", "io", "google", "android", "apps", "app", "client", "mobile", "www"}


class BuildError(Exception):
    pass


def load_runs(history, cc):
    """Return the runs for one country, oldest first. One file per date."""
    runs = {}
    for path in sorted(glob.glob(os.path.join(history, cc, "*.json.gz"))):
        day = os.path.basename(path)[: -len(".json.gz")]
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            body = json.load(fh)
        run = {
            "date": day,
            "meta": body.get("run", {}),
            "seed": bool(body.get("run", {}).get("seed", False)),
            "charts": body.get("charts", {}),
            "details": body.get("details", {}),
            "installs": body.get("installs", {}),
        }
        runs[day] = run
    return [runs[d] for d in sorted(runs)]


def install_info(run, app_id):
    """Min/max installs and rating count for an app in one run, from details or seed installs."""
    det = run["details"].get(app_id)
    if det is not None:
        return {"min": det.get("minInstalls"), "max": det.get("maxInstalls"), "ratings": det.get("ratings")}
    ins = run["installs"].get(app_id)
    if ins is not None:
        return {"min": ins.get("minInstalls"), "max": ins.get("maxInstalls"), "ratings": ins.get("ratings")}
    return None


def ranks_in_run(run):
    """{app_id: {category: rank}} for one run."""
    out = {}
    for cat, ids in run["charts"].items():
        for i, app_id in enumerate(ids):
            out.setdefault(app_id, {})[cat] = i + 1
    return out


def best_category(rk):
    """Category with the lowest rank; ties go to the category listed first."""
    best = None
    for cat, rank in rk.items():
        if best is None or rank < rk[best]:
            best = cat
    return best


def install_label(min_installs):
    if min_installs is None:
        return ""
    label = ""
    for threshold, name in INSTALL_LABELS:
        if min_installs >= threshold:
            label = name
    return label


def vertical(genre_id, genre):
    gid = genre_id or ""
    if genre in EDUCATION_LABELS or gid in EDUCATION_IDS:
        return "education"
    if gid.startswith("GAME"):
        return "games"
    return "apps"


def shard_letter(app_id):
    for seg in app_id.split("."):
        if seg and seg not in GENERIC_PACKAGE_SEGMENTS:
            c = seg[:1].lower()
            return c if c in string.ascii_lowercase else "z"
    return "z"


def parse_released(text):
    if not text:
        return None
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def updated_date(ms):
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=KOLKATA).date()


def ymd(d):
    return d.isoformat() if d is not None else None


def nearest_day(days, target, day_range, prefer_older):
    """The day in day_range closest to target; on a tie the older (larger) or newer (smaller) one."""
    lo, hi = day_range
    pool = [d for d in days if lo <= d <= hi]
    if not pool:
        return None
    return min(pool, key=lambda d: (abs(d - target), -d if prefer_older else d))


def install_change(installs, age_at_ref):
    """(vd, vw, id7) from {days before the reference run: maxInstalls}; installs[0] is the reference run.

    The reference run is the latest run for an app in the latest charts, otherwise the app's newest run.
    """
    start = nearest_day(installs, GROWTH_START_TARGET, GROWTH_START_RANGE, prefer_older=True)
    end = nearest_day(installs, GROWTH_END_TARGET, GROWTH_END_RANGE, prefer_older=False)
    if start is not None and end is not None:
        return start - end, f"{start}-{end}d", installs[end] - installs[start]
    if 0 not in installs:
        return None, None, None
    base = nearest_day(installs, FALLBACK_TARGET, FALLBACK_RANGE, prefer_older=True)
    if base is not None:
        return base, f"last {base}d", installs[0] - installs[base]
    if age_at_ref is not None and 1 <= age_at_ref <= AGE_RULE_MAX_DAYS:
        return age_at_ref, f"{age_at_ref}d age", installs[0]
    return None, None, None


def peak_daily_gain(installs, ref_date):
    """(pd15, pdt): largest one-day install gain in the peak window and the later day's date; older on a tie."""
    best = None
    for d in range(PEAK_WINDOW_DAYS + 1):
        if d in installs and d + 1 in installs:
            gain = installs[d] - installs[d + 1]
            if best is None or gain >= best[0]:
                best = (gain, d)
    if best is None:
        return None, None
    return best[0], ymd(ref_date - timedelta(days=best[1]))


def build_country(cc, runs, categories, generated_at, other_latest_ids):
    """Return (payload dict, latest_ids set, {app_id: html description})."""
    if not runs:
        raise BuildError(f"no runs for {cc}")
    latest = runs[-1]
    latest_date = date.fromisoformat(latest["date"])

    def days_ago(run):
        return (latest_date - date.fromisoformat(run["date"])).days

    # Kept snapshots: latest, plus every run in the last 7 days, plus the run closest to 30 days back.
    kept = [r for r in runs if days_ago(r) <= SNAPSHOT_WINDOW_DAYS]
    older = [r for r in runs if days_ago(r) > SNAPSHOT_WINDOW_DAYS]
    if older:
        kept.append(min(older, key=lambda r: (abs(days_ago(r) - MONTH_TARGET_DAYS), -days_ago(r))))
    kept.sort(key=lambda r: r["date"])
    kept_desc = list(reversed(kept))

    latest_ranks = ranks_in_run(latest)
    latest_ids = set(latest_ranks)

    # maxInstalls per app for every run in history (not only kept runs): growth looks back up to 21 days.
    installs_by_run = []
    for r in runs:
        by_app = {app_id: ins.get("maxInstalls") for app_id, ins in r["installs"].items()}
        by_app.update({app_id: det.get("maxInstalls") for app_id, det in r["details"].items()})
        installs_by_run.append((days_ago(r), by_app))

    # Every app charted in any kept run.
    seen = set()
    for r in kept:
        for ids in r["charts"].values():
            seen.update(ids)

    # Newest detail record per app, plus the newest non-empty description and summary. prune.py strips
    # those two fields from older runs, so the newest record may lack them.
    details_latest = {}
    text_latest = {}
    for r in reversed(runs):
        for app_id, det in r["details"].items():
            if app_id not in details_latest:
                details_latest[app_id] = (r, det)
            texts = text_latest.setdefault(app_id, {"desc": "", "sum": ""})
            texts["desc"] = texts["desc"] or det.get("descriptionHTML") or det.get("description") or ""
            texts["sum"] = texts["sum"] or det.get("summary") or ""

    apps = []
    desc = {}
    for app_id in seen:
        if app_id not in details_latest:
            continue  # no detail record in any run: cannot build a row
        _, det = details_latest[app_id]
        in_latest = app_id in latest_ids
        if in_latest:
            rk = dict(latest_ranks[app_id])
            c = best_category(rk)
        else:
            rk = {}
            c = None
            for r in kept_desc:
                rr = ranks_in_run(r).get(app_id)
                if rr:
                    c = best_category(rr)
                    break
        br = min(rk.values()) if rk else None
        genre = det.get("genre")
        genre_id = det.get("genreId")
        im = det.get("minInstalls")
        ie = det.get("maxInstalls")
        score = det.get("score")
        histogram = det.get("histogram")
        released = parse_released(det.get("released"))
        age = (latest_date - released).days if released else None

        # Install growth and peak daily gain, counted in days before the app's reference run: the latest
        # run when the app is in the latest charts, otherwise the newest run that has its installs.
        installs = {d: by_app[app_id] for d, by_app in installs_by_run if by_app.get(app_id) is not None}
        if in_latest:
            ref = 0
        else:
            ref = min(installs) if installs else 0
        installs = {d - ref: n for d, n in installs.items() if d >= ref}
        vd, vw, id7 = install_change(installs, age - ref if age is not None else None)
        vel = round(id7 / vd, 1) if id7 is not None else None
        pd15, pdt = peak_daily_gain(installs, latest_date - timedelta(days=ref))

        sh = shard_letter(app_id)
        texts = text_latest.get(app_id, {"desc": "", "sum": ""})
        desc[app_id] = {"sh": sh, "html": texts["desc"]}

        apps.append({
            "p": app_id,
            "t": det.get("title") or "",
            "d": det.get("developer") or "",
            "c": c,
            "cl": genre or "",
            "v": vertical(genre_id, genre),
            "il": 1 if in_latest else 0,
            "br": br,
            "rk": rk,
            "im": im,
            "id": install_label(im),
            "ie": ie,
            "rt": float(round(score, 1)) if score is not None else None,
            "rc": det.get("ratings"),
            "rv": det.get("reviews"),
            "st": [histogram.get(str(i), 0) for i in range(1, 6)] if histogram else None,
            "ro": ymd(released),
            "uo": ymd(updated_date(det.get("updated"))),
            "age": age,
            "vel": vel,
            "vd": vd,
            "vw": vw,
            "id7": id7,
            "pd15": pd15,
            "pdt": pdt,
            "pr": int(det.get("price") or 0),
            "cur": det.get("currency") or "",
            "iap": det.get("IAPRange") or None,
            "ads": 1 if det.get("adSupported") else 0,
            "cr": det.get("contentRating") or "",
            "sc": det.get("screenshots") or 0,
            "ic": det.get("icon") or "",
            "em": det.get("developerEmail") or "",
            "wb": det.get("developerWebsite") or None,
            "sd": texts["sum"],
            "sh": sh,
            "ex": 0 if (other_latest_ids is not None and app_id in other_latest_ids) else 1,
        })

    apps.sort(key=lambda a: (a["br"] is None, a["br"] or 0, -(a["ie"] or 0), a["p"]))

    snapshots = {}
    for r in kept:
        ranks = ranks_in_run(r)
        snap = {}
        for app_id, rk in ranks.items():
            info = install_info(r, app_id)
            snap[app_id] = {
                "im": info["min"] if info else None,
                "ie": info["max"] if info else None,
                "br": min(rk.values()),
                "bc": best_category(rk),
                "rc": info["ratings"] if info else None,
                "rk": rk,
            }
        snapshots[r["date"]] = snap

    comparisons = {}
    others = [r for r in kept if r is not latest]
    for key, label, target in COMPARISONS:
        if others:
            base = min(others, key=lambda r: (abs(days_ago(r) - target), -days_ago(r)))
            baseline, actual = base["date"], days_ago(base)
        else:
            baseline, actual = None, None
        comparisons[key] = {"key": key, "label": label, "target_days": target,
                            "baseline_run": baseline, "actual_days": actual}

    runs_meta = []
    for r in runs:
        m = r["meta"]
        runs_meta.append({
            "run_id": r["date"],
            "started_at": m.get("started_at"),
            "finished_at": m.get("finished_at"),
            "total_entries": m.get("total_entries", sum(len(v) for v in r["charts"].values())),
            "unique_apps": m.get("unique_apps", len({a for v in r["charts"].values() for a in v})),
            "categories_count": m.get("categories_count", len(r["charts"])),
            "days_ago": days_ago(r),
        })

    payload = {
        "meta": {
            "country": cc,
            "generated_at": generated_at,
            "latest_run": latest["date"],
            "runs": runs_meta,
            "snapshot_runs": [r["date"] for r in kept],
            "comparisons": comparisons,
            "categories": categories,
            "available_countries": list(COUNTRIES),
        },
        "apps": apps,
        "snapshots": snapshots,
    }
    return payload, latest_ids, desc


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def write_payloads(out_dir, payloads, descs):
    data = os.path.join(out_dir, "data")
    # IN keeps the PLAY_DATA alias line the frontend's first load relies on; US matches his US file.
    in_text = (
        'window.PLAY_DATA_BY_COUNTRY = window.PLAY_DATA_BY_COUNTRY || {};\n'
        f'window.PLAY_DATA_BY_COUNTRY["IN"] = {dumps(payloads["IN"])};\n'
        'window.PLAY_DATA = window.PLAY_DATA_BY_COUNTRY["IN"];\n'
        'window.__onCountryDataLoaded && window.__onCountryDataLoaded("IN");\n'
    )
    us_text = (
        'window.PLAY_DATA_BY_COUNTRY = window.PLAY_DATA_BY_COUNTRY || {};\n'
        f'window.PLAY_DATA_BY_COUNTRY["US"] = {dumps(payloads["US"])};\n'
        'window.__onCountryDataLoaded && window.__onCountryDataLoaded("US");\n'
    )
    write(os.path.join(data, "payload.js"), in_text)
    write(os.path.join(data, "payload_us.js"), us_text)

    shards = {letter: {} for letter in string.ascii_lowercase}
    for app_id, entry in descs.items():
        shards[entry["sh"]][app_id] = entry["html"]
    for letter in string.ascii_lowercase:
        text = (f'window.__registerDescShard && window.__registerDescShard("{letter}", '
                f'{dumps(shards[letter])});\n')
        write(os.path.join(data, "desc", f"{letter}.js"), text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--history", default=os.path.join(HERE, "out"), help="dir with <CC>/<date>.json.gz runs")
    ap.add_argument("--out", default=os.path.join(HERE, "build"), help="output dir (writes data/ under it)")
    ap.add_argument("--categories", default=os.path.join(HERE, "categories.json"),
                    help="per-country category lists, keyed by IN and US")
    args = ap.parse_args(argv)

    with open(args.categories, encoding="utf-8") as fh:
        categories_by_cc = json.load(fh)
    now = datetime.now(KOLKATA)
    generated_at = now.strftime("%Y-%m-%d %H:%M IST")

    runs_by_cc = {cc: load_runs(args.history, cc) for cc in COUNTRIES}
    # Latest-run chart membership of the other country feeds the `ex` flag, so compute it first.
    latest_ids = {cc: (set(ranks_in_run(runs_by_cc[cc][-1]).keys()) if runs_by_cc[cc] else None)
                  for cc in COUNTRIES}
    payloads, descs = {}, {}
    for cc in COUNTRIES:
        other = "US" if cc == "IN" else "IN"
        payload, _, desc = build_country(cc, runs_by_cc[cc], categories_by_cc[cc], generated_at, latest_ids[other])
        payloads[cc] = payload
        for app_id, entry in desc.items():
            descs.setdefault(app_id, entry)
        print(f"{cc}: latest {payload['meta']['latest_run']}, apps {len(payload['apps'])}, "
              f"snapshots {len(payload['snapshots'])}")
    write_payloads(args.out, payloads, descs)
    print(f"wrote {args.out}/data (desc apps: {len(descs)})")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BuildError as e:
        print(f"build failed: {e}", file=sys.stderr)
        sys.exit(1)
