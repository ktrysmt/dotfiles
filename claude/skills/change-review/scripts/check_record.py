#!/usr/bin/env python3
"""Check an axis worker's record of what it examined against the files under review.

The record (worker.md, The record) is a JSON object:
  examined:     [{paths, axis, checked, result, basis, evidence}]
  not_examined: [{paths, axis, reason}]
  leads:        [{location, axis, suspicion, missing}]

Every file of PATHS_FILE must appear, for each axis of AXES, in examined or in
not_examined. A file in neither was never looked at, and the worker's empty
finding list says nothing about it.

A 問題なし entry settles its files only when it was observed and carries its
evidence; otherwise it is unsettled, and one more look is due.

Usage: check_record.py RECORD PATHS_FILE AXES
  AXES: comma-separated axis numbers the worker owns, for example 1 or 1,2,3,4

Prints one JSON object: files, pairs (files x axes), examined, missing
([{axis, paths}]), unsettled, not_examined, leads.
Exit: 0 nothing missing or unsettled; 1 something is; 2 the record is invalid,
with the reasons on stderr.
"""
import json
import sys

RESULTS = {"問題なし", "候補", "未確認"}
BASES = {"observed", "inferred"}


def text(v):
    return isinstance(v, str) and v.strip() != ""


def check_entries(rec, key, need, errors):
    """Return the well-formed entries of rec[key]; report the others in errors."""
    entries = rec.get(key)
    if not isinstance(entries, list):
        errors.append(f"{key}: not an array")
        return []
    good = []
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            errors.append(f"{key}[{i}]: not an object")
            continue
        bad = [k for k in need if not text(e.get(k))]
        if type(e.get("axis")) is not int:
            bad.append("axis")
        if key != "leads":
            paths = e.get("paths")
            if not isinstance(paths, list) or not paths or not all(text(p) for p in paths):
                bad.append("paths")
        if key == "examined":
            if e.get("result") not in RESULTS:
                bad.append("result")
            if e.get("basis") not in BASES:
                bad.append("basis")
        if bad:
            errors.append(f"{key}[{i}]: missing or invalid {', '.join(dict.fromkeys(bad))}")
        else:
            good.append(e)
    return good


def main():
    if len(sys.argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    record, paths_file, axes_arg = sys.argv[1:]
    try:
        axes = [int(a) for a in axes_arg.split(",")]
    except ValueError:
        print(f"AXES is not a list of numbers: {axes_arg}", file=sys.stderr)
        return 2
    try:
        with open(record, encoding="utf-8") as fh:
            rec = json.load(fh)
        with open(paths_file, encoding="utf-8") as fh:
            files = list(dict.fromkeys(ln.rstrip("\n") for ln in fh if ln.strip()))
    except (OSError, ValueError) as e:
        print(f"unreadable: {e}", file=sys.stderr)
        return 2
    if not isinstance(rec, dict):
        print("the record is not an object", file=sys.stderr)
        return 2

    errors = []
    examined = check_entries(rec, "examined", ["checked"], errors)
    skipped = check_entries(rec, "not_examined", ["reason"], errors)
    leads = check_entries(rec, "leads", ["location", "suspicion", "missing"], errors)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 2

    looked = {(p, e["axis"]) for e in examined for p in e["paths"]}
    named = looked | {(p, e["axis"]) for e in skipped for p in e["paths"]}
    missing = [{"axis": a, "paths": [p for p in files if (p, a) not in named]} for a in axes]
    missing = [m for m in missing if m["paths"]]
    unsettled = [e for e in examined if e["result"] == "問題なし"
                 and (e["basis"] != "observed" or not text(e.get("evidence")))]
    print(json.dumps({
        "files": len(files),
        "pairs": len(files) * len(axes),
        "examined": sum((p, a) in looked for p in files for a in axes),
        "missing": missing,
        "unsettled": unsettled,
        "not_examined": skipped,
        "leads": leads,
    }, ensure_ascii=False))
    return 1 if missing or unsettled else 0


if __name__ == "__main__":
    sys.exit(main())
