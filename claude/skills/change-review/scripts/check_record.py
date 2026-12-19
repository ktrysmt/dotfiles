#!/usr/bin/env python3
"""Check an axis worker's record of what it examined against the units under review.

The record (worker.md, The record) is a JSON object:
  examined:     [{units, axis, checked, result, basis, evidence}]
  not_examined: [{units, axis, reason}]
  leads:        [{location, axis, suspicion, missing}]
  structure:    [{fact, evidence}]  (optional)

The units are those of structure.py's output. Every changed unit must appear,
for each axis of AXES, in examined or in not_examined; every related unit must
appear on the related axis only. A unit in neither was never looked at, and the
worker's empty finding list says nothing about it. `path#*` stands for every
unit of a file.

A 問題なし entry settles its units only when it was observed and carries its
evidence; otherwise it is unsettled, and one more look is due.

Usage: check_record.py RECORD UNITS_JSON AXES
  AXES: comma-separated axis numbers the worker owns, for example 1 or 1,2,3,4

Prints one JSON object: units, pairs (unit x axis), examined, missing
([{axis, units}]), unknown (names in the record that are no unit under review,
which is normal for what a worker read beyond them), unsettled, not_examined,
leads, structure.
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
        if key != "structure" and type(e.get("axis")) is not int:
            bad.append("axis")
        if key in ("examined", "not_examined"):
            units = e.get("units")
            if not isinstance(units, list) or not units or not all(text(u) and "#" in u for u in units):
                bad.append("units (each `path#name`)")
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
    record, units_file, axes_arg = sys.argv[1:]
    try:
        axes = [int(a) for a in axes_arg.split(",")]
    except ValueError:
        print(f"AXES is not a list of numbers: {axes_arg}", file=sys.stderr)
        return 2
    try:
        with open(record, encoding="utf-8") as fh:
            rec = json.load(fh)
        with open(units_file, encoding="utf-8") as fh:
            under_review = json.load(fh)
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
    structure = check_entries(rec, "structure", ["fact", "evidence"], errors) if "structure" in rec else []
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 2

    changed = [u["unit"] for u in under_review["changed"]]
    related = [u["unit"] for u in under_review["related"]]
    path_of = {u["unit"]: u["path"] for u in under_review["changed"] + under_review["related"]}
    due = [(u, a) for a in axes for u in changed + (related if a == under_review["related_axis"] else [])]

    def pairs(entries):
        """The due pairs the entries name, and the names that match none."""
        named = {(u, e["axis"]) for e in entries for u in e["units"]}
        return {(u, a) for u, a in due if (u, a) in named or (path_of[u] + "#*", a) in named}, named

    looked, named = pairs(examined)
    stated, named_too = pairs(skipped)
    missing = [{"axis": a, "units": [u for u, b in due if b == a and (u, a) not in looked | stated]} for a in axes]
    missing = [m for m in missing if m["units"]]
    known = set(changed + related)
    unsettled = [e for e in examined if e["result"] == "問題なし"
                 and (e["basis"] != "observed" or not text(e.get("evidence")))]
    print(json.dumps({
        "units": len(known),
        "pairs": len(due),
        "examined": len(looked),
        "missing": missing,
        "unknown": sorted({u for u, _ in named | named_too if u not in known and not u.endswith("#*")}),
        "unsettled": unsettled,
        "not_examined": skipped,
        "leads": leads,
        "structure": structure,
    }, ensure_ascii=False))
    return 1 if missing or unsettled else 0


if __name__ == "__main__":
    sys.exit(main())
