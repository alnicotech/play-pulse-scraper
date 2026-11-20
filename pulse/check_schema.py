#!/usr/bin/env python3
"""Compare Play Pulse output against Rhlkumar's reference data. Prints PASS/FAIL per check; exit 1 on any FAIL.

Usage: python3 pulse/check_schema.py OUR_DATA_DIR HIS_DATA_DIR   (both dirs hold payload.js, payload_us.js, desc/)
Stdlib only.
"""
import json
import os
import re
import sys

PREFIX = {"IN": 'window.PLAY_DATA_BY_COUNTRY["IN"] = ', "US": 'window.PLAY_DATA_BY_COUNTRY["US"] = '}
FILES = {"IN": "payload.js", "US": "payload_us.js"}
DESC_RE = re.compile(r'^window\.__registerDescShard && window\.__registerDescShard\("([a-z])", (.*)\);\n$', re.S)

results = []


def record(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def load_payload(data_dir, cc):
    with open(os.path.join(data_dir, FILES[cc]), encoding="utf-8") as fh:
        text = fh.read()
    start = text.index(PREFIX[cc]) + len(PREFIX[cc])
    obj, end = json.JSONDecoder().raw_decode(text, start)
    return obj, text[:start], text[end:]


def type_names(values):
    return {type(v).__name__ for v in values}


def col_types(rows):
    """Union of observed types per key over all rows."""
    out = {}
    for row in rows:
        for k, v in row.items():
            out.setdefault(k, set()).add(type(v).__name__)
    return out


def type_ok(ours, his):
    """Observed non-null types of ours must be allowed by his; an int is acceptable where he has a float."""
    return ours <= his or (ours == {"int"} and "float" in his)


def check_apps(cc, ours, his):
    if not ours["apps"] or not his["apps"]:
        record(f"{cc} apps non-empty on both sides", False, f"ours={len(ours['apps'])} his={len(his['apps'])}")
        return
    ok_keys = list(ours["apps"][0].keys()) == list(his["apps"][0].keys())
    record(f"{cc} apps[0] key set and order equal", ok_keys,
           f"ours={len(ours['apps'][0])} his={len(his['apps'][0])}")
    ot, ht = col_types(ours["apps"]), col_types(his["apps"])
    problems = []
    for k in his["apps"][0]:
        o = ot.get(k, set()) - {"NoneType"}
        h = ht.get(k, set()) - {"NoneType"}
        if o and h and not type_ok(o, h):
            problems.append((k, sorted(o), sorted(h)))
        if "NoneType" in ot.get(k, set()) and "NoneType" not in ht.get(k, set()):
            problems.append((k, "null where he never has null", sorted(h)))
    record(f"{cc} apps: per-key value types match (nulls only where he has nulls)", not problems,
           f"problems={problems[:8]}" if problems else f"keys={len(his['apps'][0])}")


def check_meta(cc, ours, his):
    record(f"{cc} meta top-level keys equal", list(ours["meta"].keys()) == list(his["meta"].keys()),
           f"ours={list(ours['meta'].keys())}")
    oc, hc = ours["meta"]["comparisons"], his["meta"]["comparisons"]
    shape_ok = list(oc.keys()) == list(hc.keys())
    for k in hc:
        shape_ok = shape_ok and list(oc[k].keys()) == list(hc[k].keys())
        shape_ok = shape_ok and all(type(oc[k][f]) is type(hc[k][f]) or hc[k][f] is None
                                    for f in hc[k] if f not in ("baseline_run", "actual_days"))
        shape_ok = shape_ok and oc[k]["label"] == hc[k]["label"] and oc[k]["target_days"] == hc[k]["target_days"]
    record(f"{cc} meta.comparisons shape and labels equal", shape_ok)
    rk_ok = list(ours["meta"]["runs"][0].keys()) == list(his["meta"]["runs"][0].keys())
    record(f"{cc} meta.runs[0] keys equal", rk_ok)
    cat_ok = ours["meta"]["categories"] == his["meta"]["categories"]
    record(f"{cc} meta.categories identical to his", cat_ok)
    snap_his = next(iter(his["snapshots"].values()))
    snap_ours = next(iter(ours["snapshots"].values()))
    sk_ok = list(next(iter(snap_ours.values())).keys()) == list(next(iter(snap_his.values())).keys())
    record(f"{cc} snapshots entry keys/order equal", sk_ok,
           f"ours={list(next(iter(snap_ours.values())).keys())} his={list(next(iter(snap_his.values())).keys())}")


def check_wrappers(cc, ours_pre, ours_post, his_pre, his_post):
    same = ours_pre == his_pre and ours_post == his_post
    record(f"{cc} payload wrapper (text before and after JSON) equals his", same,
           "" if same else f"ours post={ours_post!r} his post={his_post!r}")


def check_desc(ours_dir, his_dir):
    ours_a = open(os.path.join(ours_dir, "desc", "a.js"), encoding="utf-8").read()
    his_a = open(os.path.join(his_dir, "desc", "a.js"), encoding="utf-8").read()
    mo, mh = DESC_RE.match(ours_a), DESC_RE.match(his_a)
    record("desc shard wrapper equal (a.js)", bool(mo and mh),
           "" if (mo and mh) else "regex did not match one of the files")
    oj = json.JSONDecoder().raw_decode(mo.group(2))[0] if mo else {}
    hj = json.JSONDecoder().raw_decode(mh.group(2))[0] if mh else {}
    record("desc shard value is a JSON object of appId -> HTML", isinstance(oj, dict) and isinstance(hj, dict))
    letters = sorted(f[:-3] for f in os.listdir(os.path.join(ours_dir, "desc")) if f.endswith(".js"))
    record("desc has shards a..z", letters == list("abcdefghijklmnopqrstuvwxyz"), f"count={len(letters)}")


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    ours_dir, his_dir = argv[1], argv[2]
    for cc in ("IN", "US"):
        ours, opre, opost = load_payload(ours_dir, cc)
        his, hpre, hpost = load_payload(his_dir, cc)
        check_apps(cc, ours, his)
        check_meta(cc, ours, his)
        check_wrappers(cc, opre, opost, hpre, hpost)
    check_desc(ours_dir, his_dir)
    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
