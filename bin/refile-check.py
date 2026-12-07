#!/usr/bin/env python3
"""Is this edit to a published fact a permitted re-file? (SCHEMA.md §1 Fact schema, §4 publish.sh contract)

Facts are write-once except for three frontmatter keys, which are filing rather
than assertion:

  skills:        which index shards carry the fact  -> lifecycle event `refile`
  verify:        the re-check /kb-maintain runs     -> lifecycle event `reverify`
  unverifiable:  why no such re-check is possible   -> lifecycle event `reverify`

None changes what the fact claims, and all are routinely unknowable when a fact
is first written. `verify:` and `unverifiable:` share an event because they are
one decision with two outcomes; swapping between them is the common edit.
publish.sh calls this for every modified path under facts/; check-append.sh
calls it for the CI range.

The permitted key set comes from kblib.MUTABLE_KEY_EVENTS — this module does not
carry its own copy.

Usage
  refile-check.py <fact-path> [--old <rev>] [--new <rev>] [--lifecycle <path>]

  <fact-path>   repo-relative path of the fact
  --old <rev>   git revision holding the committed version (default HEAD)
  --new <rev>   git revision holding the edited version (default: working tree)
  --lifecycle   lifecycle.jsonl to search for the matching row
                (default: the working copy; pass a rev with --new to use
                `<rev>:lifecycle.jsonl`)

Exit codes
  0  a permitted edit: only the mutable filing keys changed AND
     lifecycle.jsonl gained a row {"fact": <id>, "event": <event>} for EACH
     key that changed, whose `evidence` names the change
  1  refused; the reason is printed on stderr
  2  usage / cannot read either version
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kblib  # noqa: E402


def git_show(root: str, rev: str, path: str) -> str | None:
    res = subprocess.run(["git", "-C", root, "show", "%s:%s" % (rev, path)],
                         capture_output=True, text=True)
    if res.returncode != 0:
        return None
    return res.stdout


def read_working(root: str, path: str) -> str | None:
    try:
        with open(os.path.join(root, path), "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def new_lifecycle_rows(root: str, old_rev: str, new_rev: str | None) -> list[dict]:
    """Rows present in the new lifecycle.jsonl but not in the old one."""
    old_text = git_show(root, old_rev, "lifecycle.jsonl") or ""
    if new_rev:
        new_text = git_show(root, new_rev, "lifecycle.jsonl") or ""
    else:
        new_text = read_working(root, "lifecycle.jsonl") or ""
    if not new_text.startswith(old_text):
        return []  # not an append; publish.sh refuses that on its own
    rows = []
    for line in new_text[len(old_text):].splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="permitted re-file check for one fact")
    ap.add_argument("path")
    ap.add_argument("--old", default="HEAD")
    ap.add_argument("--new", default=None)
    ap.add_argument("--root", default=None)
    args = ap.parse_args(argv)

    root = kblib.kb_root(args.root)
    path = args.path

    old_text = git_show(root, args.old, path)
    if old_text is None:
        print("refile-check: %s: no committed version at %s" % (path, args.old), file=sys.stderr)
        return 2
    new_text = git_show(root, args.new, path) if args.new else read_working(root, path)
    if new_text is None:
        print("refile-check: %s: cannot read the edited version" % path, file=sys.stderr)
        return 2

    try:
        kind, detail = kblib.fact_diff_kind(old_text, new_text, path)
    except kblib.KbError as exc:
        print("refile-check: %s" % exc, file=sys.stderr)
        return 1

    if kind == "unchanged":
        return 0
    if kind == "frozen":
        print("refile-check: %s: %s (facts are write-once; only %s may change, anything "
              "else is a new fact with `supersedes:`)"
              % (path, detail, ", ".join("`%s:`" % k for k in sorted(kblib.MUTABLE_FACT_KEYS))),
              file=sys.stderr)
        return 1

    fact_id = os.path.splitext(os.path.basename(path))[0]
    rows = new_lifecycle_rows(root, args.old, args.new)
    required = kind.split("+")
    missing = [
        event for event in required
        if not any(r.get("event") == event and r.get("fact") == fact_id for r in rows)
    ]
    if missing:
        print("refile-check: %s: %s but lifecycle.jsonl gained no %s row(s) for \"%s\"" % (
            path, detail,
            ", ".join("{\"event\": \"%s\"}" % e for e in missing), fact_id),
            file=sys.stderr)
        return 1
    print("refile-check: %s: %s" % (path, detail))
    return 0


if __name__ == "__main__":
    sys.exit(main())
