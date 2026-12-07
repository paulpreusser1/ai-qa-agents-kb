#!/usr/bin/env python3
"""Regenerate index/ from facts/ + lifecycle.jsonl (SCHEMA.md §3 Index format).

Writes one shard per known skill (bin/skills.txt), plus codebase.md, ARCHIVE.md and
ROUTER.md. index/ is generated and gitignored: never edit it by hand.

A shard line is `<scope>/<id> | <index_line>`, so the prefix is the literal
path of the body under facts/ (`codebase/no-zero-row-lists` -> facts/codebase/
no-zero-row-lists.md). Readers holding a bare id guessed the scope directory
and lost retrievals to wrong guesses, then paid for `find` calls instead. The
100-char cap applies to the authored part, `<id> | <index_line>`, exactly as
lint.py checks it; the scope prefix is added at render time and is not counted,
so a rendered line may reach 109 characters and no fact needs re-authoring.

Exit codes
  0  index written (near-duplicate warnings may have been printed to stderr)
  1  refusal: duplicate id, missing index_line, an index line over 100 chars,
     or a fact whose frontmatter does not parse
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kblib  # noqa: E402

LINE_CAP = 100
NEAR_DUPLICATE = 0.8


def render_line(fact_id: str, index_line: str) -> str:
    """The authored part of a shard line; this is what the 100-char cap measures."""
    return "%s | %s" % (fact_id, index_line)


def render_shard_line(scope_dir: str, fact_id: str, index_line: str) -> str:
    """The line as written into a shard: the authored part behind its scope directory."""
    if scope_dir:
        return "%s/%s" % (scope_dir, render_line(fact_id, index_line))
    return render_line(fact_id, index_line)


def build(root: str):
    facts, parse_errors = kblib.load_facts(root)
    errors = list(parse_errors)

    seen: dict[str, str] = {}
    for f in facts:
        fid = f.id
        if not fid:
            errors.append("%s: missing `id`" % f.rel)
            continue
        if fid in seen:
            errors.append("duplicate id %r in %s and %s" % (fid, seen[fid], f.rel))
            continue
        seen[fid] = f.rel
        if not f.data.get("index_line"):
            errors.append("%s: missing `index_line` (required)" % f.rel)
            continue
        line = render_line(fid, str(f.data["index_line"]))
        if len(line) > LINE_CAP:
            errors.append(
                "%s: index line is %d chars, cap is %d: %r"
                % (f.rel, len(line), LINE_CAP, line)
            )
    return facts, errors


def near_duplicate_warnings(entries: list[tuple[str, str, str]]) -> list[str]:
    """entries: (shard, id, index_line). Warn on Jaccard >= 0.8 within a shard."""
    warnings = []
    by_shard: dict[str, list[tuple[str, set]]] = {}
    for shard, fid, line in entries:
        by_shard.setdefault(shard, []).append((fid, kblib.tokens(line)))
    for shard, items in sorted(by_shard.items()):
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                score = kblib.jaccard(items[i][1], items[j][1])
                if score >= NEAR_DUPLICATE:
                    warnings.append(
                        "WARN near-identical index lines in %s: %s ~ %s (jaccard %.2f)"
                        % (shard, items[i][0], items[j][0], score)
                    )
    return warnings


def write_shard(root: str, name: str, rows: list[tuple[str, str, str]], ts: str) -> None:
    """rows: (id, index_line, scope_dir). Sorted by id so the shard is stable across scopes."""
    path = os.path.join(root, "index", "%s.md" % name)
    lines = ["# %s · %d facts · %s" % (name, len(rows), ts)]
    for fid, index_line, scope_dir in sorted(rows):
        lines.append(render_shard_line(scope_dir, fid, index_line))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="regenerate index/ from facts/")
    ap.add_argument("--root", default=None, help="KB toplevel (default: parent of bin/)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    root = kblib.kb_root(args.root)
    try:
        kblib.check_basename(root)
    except kblib.KbError as exc:
        print("reindex: %s" % exc, file=sys.stderr)
        return 1

    facts, errors = build(root)
    if errors:
        for e in errors:
            print("reindex: ERROR %s" % e, file=sys.stderr)
        return 1

    lifecycle, life_errors = kblib.read_jsonl(os.path.join(root, "lifecycle.jsonl"))
    for e in life_errors:
        print("reindex: ERROR %s" % e, file=sys.stderr)
    if life_errors:
        return 1
    folded = kblib.fold_lifecycle(lifecycle, facts)

    ts = kblib.now_iso()
    skills = kblib.known_skills(root)
    os.makedirs(os.path.join(root, "index"), exist_ok=True)

    shards: dict[str, list[tuple[str, str, str]]] = {s: [] for s in skills}
    codebase: list[tuple[str, str, str]] = []
    archived: list[tuple[str, str, str]] = []
    dup_entries: list[tuple[str, str, str]] = []
    unknown_skills: list[str] = []

    for f in facts:
        fid = f.id
        line = str(f.data["index_line"])
        entry = (fid, line, f.scope_dir)
        if kblib.state_of(fid, folded) == "archived":
            archived.append(entry)
            continue
        for s in f.skills():
            if s in shards:
                shards[s].append(entry)
                dup_entries.append((s, fid, line))
            else:
                unknown_skills.append("%s: unknown skill %r (not in bin/skills.txt)" % (f.rel, s))
        if f.data.get("scope") == "codebase":
            codebase.append(entry)
            dup_entries.append(("codebase", fid, line))

    for w in sorted(set(unknown_skills)):
        print("reindex: WARN %s" % w, file=sys.stderr)
    for w in near_duplicate_warnings(dup_entries):
        print("reindex: %s" % w, file=sys.stderr)

    for s in skills:
        write_shard(root, s, shards[s], ts)
    write_shard(root, "codebase", codebase, ts)
    write_shard(root, "ARCHIVE", archived, ts)

    active = sum(1 for f in facts if kblib.state_of(f.id, folded) != "archived")
    router = [
        "# ROUTER · %d shards · %s" % (len(skills) + 2, ts),
        "",
        "%d active facts, %d archived. Read the shard for your skill, then the fact file: "
        "a line starts with `<scope>/<id>`, and the body is at facts/<scope>/<id>.md."
        % (active, len(archived)),
        "",
    ]
    for s in skills:
        router.append("index/%s.md | %d" % (s, len(shards[s])))
    router.append("index/codebase.md | %d" % len(codebase))
    router.append("index/ARCHIVE.md | %d" % len(archived))
    with open(os.path.join(root, "index", "ROUTER.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(router) + "\n")

    if not args.quiet:
        print("reindex: %d facts (%d active, %d archived) into %d shards"
              % (len(facts), active, len(archived), len(skills) + 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
