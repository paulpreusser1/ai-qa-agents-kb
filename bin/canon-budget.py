#!/usr/bin/env python3
"""Token budget check for canon files.

Canon files live in ai-qa-agents under `.claude/rules/`. Each carries `budget_tokens` in its
frontmatter. The whole file — frontmatter included, because the harness loads
all of it — must fit: ceil(len(text) / 4) <= budget_tokens.

Usage
  python3 bin/canon-budget.py <file-or-dir>...  [--json]

For a directory every `*.md` under it (recursively) is checked.

Output, one line per file:
  <path> <tokens>/<budget> OK|OVER (headroom <n>)
With --json: a JSON array of {path, tokens, budget, headroom, ok}.

Exit codes
  0  every file fits
  1  any file is OVER, lacks `budget_tokens`, or cannot be parsed
  2  usage error / no .md files found
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kblib  # noqa: E402

CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def collect(paths: list[str]) -> list[str]:
    out: list[str] = []
    for p in paths:
        if os.path.isdir(p):
            for dirpath, _dirs, files in os.walk(p):
                for f in sorted(files):
                    if f.endswith(".md"):
                        out.append(os.path.join(dirpath, f))
        elif os.path.isfile(p):
            out.append(p)
        else:
            raise kblib.KbError("no such file or directory: %s" % p)
    return sorted(set(out))


def check_file(path: str) -> dict:
    """Return a result dict; `error` set when the file cannot be judged."""
    res = {"path": path, "tokens": None, "budget": None, "headroom": None,
           "ok": False, "error": None}
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        res["error"] = "cannot read: %s" % exc
        return res
    try:
        fm, _body = kblib.parse_frontmatter(text, where=path)
    except kblib.KbError as exc:
        res["error"] = str(exc)
        return res
    budget = fm.get("budget_tokens")
    if not isinstance(budget, int) or isinstance(budget, bool) or budget <= 0:
        res["error"] = "%s: `budget_tokens` missing or not a positive integer" % path
        return res
    tokens = estimate_tokens(text)
    res.update(tokens=tokens, budget=budget, headroom=budget - tokens,
               ok=tokens <= budget)
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="+", help="canon .md files or directories")
    ap.add_argument("--json", action="store_true", dest="as_json",
                    help="emit a JSON array instead of text lines")
    args = ap.parse_args(argv)

    try:
        files = collect(args.paths)
    except kblib.KbError as exc:
        kblib.eprint("canon-budget: %s" % exc)
        return 2
    if not files:
        kblib.eprint("canon-budget: no .md files found under %s" % ", ".join(args.paths))
        return 2

    results = [check_file(f) for f in files]
    failed = False
    if args.as_json:
        print(json.dumps(results, indent=2))
    for r in results:
        if r["error"]:
            failed = True
            if not args.as_json:
                print("%s ERROR %s" % (r["path"], r["error"]))
            continue
        if not r["ok"]:
            failed = True
        if not args.as_json:
            print("%s %d/%d %s (headroom %d)" % (
                r["path"], r["tokens"], r["budget"],
                "OK" if r["ok"] else "OVER", r["headroom"]))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
