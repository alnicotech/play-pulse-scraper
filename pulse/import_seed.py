#!/usr/bin/env python3
"""Seed Play Pulse history from Rhlkumar's kept snapshots so week/month comparisons work from day one.

Reads <his payload>.js (IN and US) and writes <history>/<CC>/<date>.json.gz for each kept snapshot date.
Charts are rebuilt from each app's per-category ranks (rk). Details are absent; installs (min/max/ratings)
are kept from the snapshot so growth math works. Seed runs carry "seed": true in their run block.
Existing real runs (same date and country) are never overwritten.
Two modes:
  --his-data DIR  convert his payload.js / payload_us.js into run files (done once, output committed to pulse/seed/)
  --from-seed DIR copy committed seed run files (DIR/<CC>/<date>.json.gz) into --history (used by CI on first run)
Usage: python3 pulse/import_seed.py --his-data PATH/TO/play_store/data --history pulse/seed
       python3 pulse/import_seed.py --from-seed pulse/seed --history pulse/out
"""
import argparse
import glob
import gzip
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PREFIX = {"IN": 'window.PLAY_DATA_BY_COUNTRY["IN"] = ', "US": 'window.PLAY_DATA_BY_COUNTRY["US"] = '}
FILES = {"IN": "payload.js", "US": "payload_us.js"}


def read_payload(path, cc):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    marker = PREFIX[cc]
    start = text.index(marker) + len(marker)
    obj, _ = json.JSONDecoder().raw_decode(text, start)
    return obj


def seed_run(day, snap, his_runs):
    charts = {}
    installs = {}
    for app_id, s in snap.items():
        for cat, rank in (s.get("rk") or {}).items():
            charts.setdefault(cat, []).append((rank, app_id))
        installs[app_id] = {"minInstalls": s.get("im"), "maxInstalls": s.get("ie"), "ratings": s.get("rc")}
    ordered = {cat: [app_id for _, app_id in sorted(entries)] for cat, entries in charts.items()}
    his = his_runs.get(day, {})
    run = {
        "run_id": day,
        "started_at": his.get("started_at"),
        "finished_at": his.get("finished_at"),
        "total_entries": sum(len(v) for v in ordered.values()),
        "unique_apps": len(snap),
        "categories_count": his.get("categories_count", len(ordered)),
        "seed": True,
    }
    return {"run": run, "charts": ordered, "details": {}, "installs": installs}


def copy_seed(seed_dir, history):
    written = skipped = 0
    for src in sorted(glob.glob(os.path.join(seed_dir, "*", "*.json.gz"))):
        cc, name = os.path.basename(os.path.dirname(src)), os.path.basename(src)
        target = os.path.join(history, cc, name)
        if os.path.exists(target):
            skipped += 1
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(src, target)
        written += 1
        print(f"copy {cc} {name[:-len('.json.gz')]} -> {target}")
    print(f"done: copied {written}, skipped {skipped}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--his-data", help="dir holding his data/ payload files, e.g. .../play_store/data")
    ap.add_argument("--from-seed", help="dir of committed seed run files to copy into --history")
    ap.add_argument("--history", default=os.path.join(HERE, "out"))
    args = ap.parse_args(argv)
    if bool(args.his_data) == bool(args.from_seed):
        ap.error("pass exactly one of --his-data or --from-seed")
    if args.from_seed:
        return copy_seed(args.from_seed, args.history)
    written = skipped = 0
    for cc in ("IN", "US"):
        payload = read_payload(os.path.join(args.his_data, FILES[cc]), cc)
        his_runs = {r["run_id"]: r for r in payload["meta"]["runs"]}
        out_dir = os.path.join(args.history, cc)
        os.makedirs(out_dir, exist_ok=True)
        for day, snap in payload["snapshots"].items():
            target = os.path.join(out_dir, f"{day}.json.gz")
            if os.path.exists(target):
                skipped += 1
                print(f"skip {cc} {day}: exists (real runs are never overwritten)")
                continue
            body = seed_run(day, snap, his_runs)
            with gzip.open(target, "wt", encoding="utf-8") as fh:
                json.dump(body, fh, ensure_ascii=False)
            written += 1
            print(f"seed {cc} {day}: apps {len(snap)}, categories {len(body['charts'])} -> {target}")
    print(f"done: wrote {written}, skipped {skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
