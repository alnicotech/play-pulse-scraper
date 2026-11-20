#!/usr/bin/env python3
"""Play Pulse history pruner. Keeps the history dir small enough for CI artifacts.

(a) Deletes run files dated more than --keep-days (default 35) before today.
(b) For runs dated more than --strip-after-days (default 1) before today, removes description,
    descriptionHTML and summary from every details record, and rewrites the gzip. Everything else is kept.
Idempotent: a second run changes nothing. Stdlib only.
Usage: python3 pulse/prune.py --history pulse/out [--today YYYY-MM-DD]
"""
import argparse
import glob
import gzip
import json
import os
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
KOLKATA = ZoneInfo("Asia/Kolkata")
COUNTRIES = ("IN", "US")
TEXT_FIELDS = ("description", "descriptionHTML", "summary")


def run_day(path):
    return date.fromisoformat(os.path.basename(path)[: -len(".json.gz")])


def strip_text(path):
    """Rewrite the run without TEXT_FIELDS in its details. Returns the number of records changed."""
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        body = json.load(fh)
    changed = 0
    for det in body.get("details", {}).values():
        for field in TEXT_FIELDS:
            if field in det:
                del det[field]
                changed += 1
    if changed:
        tmp = f"{path}.tmp"
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(body, fh, ensure_ascii=False)
        os.replace(tmp, path)
    return changed


def prune(history, today, keep_days, strip_after_days):
    deleted = stripped = untouched = fields = 0
    for cc in COUNTRIES:
        for path in sorted(glob.glob(os.path.join(history, cc, "*.json.gz"))):
            age = (today - run_day(path)).days
            if age > keep_days:
                os.remove(path)
                deleted += 1
                print(f"delete {cc} {os.path.basename(path)} (age {age}d)")
            elif age > strip_after_days:
                n = strip_text(path)
                if n:
                    stripped += 1
                    fields += n
                    print(f"strip  {cc} {os.path.basename(path)} (age {age}d): {n} text fields")
                else:
                    untouched += 1
            else:
                untouched += 1
    print(f"done: deleted {deleted}, stripped {stripped} files ({fields} fields), unchanged {untouched}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--history", default=os.path.join(HERE, "out"), help="dir with <CC>/<date>.json.gz runs")
    ap.add_argument("--today", help="YYYY-MM-DD; default: today in Asia/Kolkata")
    ap.add_argument("--keep-days", type=int, default=35)
    ap.add_argument("--strip-after-days", type=int, default=1)
    args = ap.parse_args(argv)
    today = date.fromisoformat(args.today) if args.today else datetime.now(KOLKATA).date()
    return prune(args.history, today, args.keep_days, args.strip_after_days)


if __name__ == "__main__":
    sys.exit(main())
