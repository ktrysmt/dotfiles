#!/usr/bin/env python3
"""Save and reuse the check list of change-review's lookahead, per pull request.

lookahead.md Step L0 item 4 derives the build, lint and test commands from the
repository's CI definitions and task-runner files. Those files rarely change
between the review rounds of one PR, and reading them costs the main session
on every round. This script keeps the derived list next to the PR cache and
hands it back while the files it was derived from are unchanged.

"Unchanged" means: `git ls-tree -r <sha> -- <pathspecs>` at the new base sha
prints exactly what it printed when the list was saved. The pathspecs are
every file or directory searched for checks, so a CI file added to a searched
directory, removed, or edited makes the saved list stale.

Usage:
  checks_cache.py load CACHE_JSON REPO SHA OUT_JSON
      Prints `reuse checks=<n>` and writes {"pathspecs", "checks"} to OUT_JSON
      (exit 0), or prints `absent` or `stale: <reason>` (exit 1).
  checks_cache.py save CHECKS_JSON REPO SHA CACHE_JSON
      CHECKS_JSON is {"pathspecs": [...], "checks": [...]}, written by the
      checks deriver of lookahead.md. Records the listing at SHA and writes
      CACHE_JSON.
      Prints `saved checks=<n> files=<m>` (exit 0), or `error: <reason>` (exit 2).
REPO is the repository root; nothing in it is changed.
"""
import json
import os
import subprocess
import sys


def listing(repo, sha, pathspecs):
    p = subprocess.run(["git", "-C", repo, "ls-tree", "-r", sha, "--"] + pathspecs,
                       capture_output=True, text=True, check=False)
    if p.returncode != 0:
        raise RuntimeError((p.stderr.strip().splitlines() or ["git ls-tree failed"])[0])
    return p.stdout


def load(cache_json, repo, sha, out_json):
    if not os.path.exists(cache_json):
        print("absent")
        return 1
    try:
        with open(cache_json, encoding="utf-8") as fh:
            saved = json.load(fh)
        specs = saved["pathspecs"]
        if not specs:
            print("stale: no pathspecs recorded")
            return 1
        now = listing(repo, sha, specs)
    except (OSError, ValueError, KeyError, RuntimeError) as e:
        print(f"stale: {e}")
        return 1
    if now != saved.get("listing"):
        print(f"stale: CI definition files changed since {saved.get('sha', '?')[:12]}")
        return 1
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump({"pathspecs": specs, "checks": saved.get("checks", [])}, fh, ensure_ascii=False, indent=1)
    print(f"reuse checks={len(saved.get('checks', []))}")
    return 0


def save(checks_json, repo, sha, cache_json):
    try:
        with open(checks_json, encoding="utf-8") as fh:
            data = json.load(fh)
        specs, checks = data["pathspecs"], data["checks"]
        if not specs:
            raise ValueError("pathspecs is empty")
        now = listing(repo, sha, specs)
    except (OSError, ValueError, KeyError, RuntimeError) as e:
        print(f"error: {e}")
        return 2
    tmp = cache_json + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"sha": sha, "pathspecs": specs, "listing": now, "checks": checks},
                  fh, ensure_ascii=False, indent=1)
    os.replace(tmp, cache_json)
    print(f"saved checks={len(checks)} files={len(now.splitlines())}")
    return 0


def main():
    if len(sys.argv) != 6 or sys.argv[1] not in ("load", "save"):
        print(__doc__, file=sys.stderr)
        return 2
    return (load if sys.argv[1] == "load" else save)(*sys.argv[2:])


if __name__ == "__main__":
    sys.exit(main())
