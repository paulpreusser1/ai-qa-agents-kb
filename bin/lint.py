#!/usr/bin/env python3
"""Schema lint for facts/ and the append-only jsonl rows (SCHEMA.md §1 Fact schema, §2 Row schemas).

Exit codes
  0  clean (warnings may have been printed)
  1  at least one violation
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kblib  # noqa: E402

LINE_CAP = 100
SYMPTOM_CAP = 60

REQUIRED = [
    "id",
    "scope",
    "skills",
    "index_line",
    "symptoms",
    "claim",
    "author",
    "source",
    "durability",
]

KNOWN_KEYS = set(REQUIRED) | {
    "observed_on",
    "ticket",
    "ticket_confidence",
    "first_seen_run",
    "verify",
    "unverifiable",
    "supersedes",
    "nominate_canon",
}

SCOPES = {"workflow", "codebase"}
SOURCES = {"capture", "migration", "backfill", "human"}
DURABILITIES = {"permanent", "product", "environment"}
TICKET_CONFIDENCE = {"high", "low"}

# Facts are read by every profile on a machine that may run two app stacks, so a
# fact must not name one of them: no `127.0.0.1:<port>`, no `localhost/...`. It says
# "the database service", "`$APP_BASE_URL`", "the active profile's compose project".
# Enforced on new facts only (untracked or staged-as-added under facts/).
# A fact that is genuinely about one stack carries the marker in its body.
INSTANCE_RE = re.compile(r"127\.0\.0\.1:\d+|localhost(:\d+)?/")
INSTANCE_MARKER = "<!-- instance-specific -->"

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

# heuristic: a literal a future agent could grep for
GREPPABLE = [
    re.compile(r"[\"'][^\"']+[\"']"),          # quoted string
    re.compile(r"[A-Za-z0-9]+[_.-][A-Za-z0-9]+"),  # snake / dotted / dashed identifier
    re.compile(r"[a-z]+[A-Z][A-Za-z]*"),       # camelCase
    re.compile(r"\d"),                          # a number
    re.compile(r"/[A-Za-z0-9_.-]+"),           # a path fragment
]

FIX_VOCABULARY = [
    "fix",
    "should",
    "must",
    "always",
    "never",
    "instead",
    "use",
    "solution",
    "workaround",
]

# Whole-word match. A substring test flagged "use" inside "cause" and
# "because", and would flag "fix" in "prefix", "solution" in "resolution".
FIX_VOCABULARY_RE = [
    re.compile(r"\b%s\b" % re.escape(w.strip())) for w in FIX_VOCABULARY
]

LEDGER_ACTIONS = {"add", "park", "drop", "merge", "recurrence", "flag", "none"}
LIFECYCLE_EVENTS = kblib.LIFECYCLE_EVENTS
LIFECYCLE_BY = {"audit", "maintain", "human", "migration"}
STATS_EVENTS = {"hit", "shard", "canon"}
STATS_AGENTS = {"main", "sub", "unknown"}
STATS_TOOLS = {"Read", "hook"}


class Report:
    def __init__(self):
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        self.warnings.append(msg)


def is_greppable(s: str) -> bool:
    return any(rx.search(s) for rx in GREPPABLE)


def new_fact_paths(root: str) -> set[str]:
    """Repo-relative paths under facts/ that are not yet in HEAD (untracked, or staged as
    added). Empty when git is unavailable, so the instance rule then checks nothing."""
    import subprocess

    paths: set[str] = set()
    for args in (
        ["git", "ls-files", "--others", "--exclude-standard", "--", "facts"],
        ["git", "diff", "--cached", "--name-only", "--diff-filter=A", "--", "facts"],
    ):
        try:
            out = subprocess.run(args, cwd=root, capture_output=True, text=True, check=True).stdout
        except Exception:
            continue
        paths.update(line.strip() for line in out.splitlines() if line.strip())
    return paths


def lint_facts(root: str, rep: Report) -> None:
    facts, parse_errors = kblib.load_facts(root)
    new_paths = new_fact_paths(root)
    for e in parse_errors:
        rep.error(e)
    try:
        skills = set(kblib.known_skills(root))
    except OSError as exc:
        rep.error("bin/skills.txt unreadable: %s" % exc)
        skills = set()

    seen: dict[str, str] = {}
    for f in facts:
        d = f.data
        rel = f.rel

        for key in REQUIRED:
            if d.get(key) in (None, "", []):
                rep.error("%s: missing required field `%s`" % (rel, key))

        fid = d.get("id")
        if fid:
            if not isinstance(fid, str) or not ID_RE.match(fid):
                rep.error("%s: id %r must match ^[a-z0-9][a-z0-9-]*$" % (rel, fid))
            if fid != f.stem:
                rep.error("%s: id %r does not match filename stem %r" % (rel, fid, f.stem))
            if fid in seen:
                rep.error("%s: duplicate id %r (also in %s)" % (rel, fid, seen[fid]))
            else:
                seen[fid] = rel

        scope = d.get("scope")
        if scope is not None and scope not in SCOPES:
            rep.error("%s: scope %r not in %s" % (rel, scope, sorted(SCOPES)))
        if f.scope_dir and scope and f.scope_dir != scope:
            rep.error(
                "%s: lives under facts/%s/ but scope is %r"
                % (rel, f.scope_dir, scope)
            )

        sk = f.skills()
        if sk and skills:
            for s in sk:
                if s not in skills:
                    rep.error("%s: skill %r is not in bin/skills.txt" % (rel, s))

        index_line = d.get("index_line")
        if index_line:
            rendered = "%s | %s" % (fid or f.stem, index_line)
            if len(rendered) > LINE_CAP:
                rep.error(
                    "%s: rendered index line is %d chars (cap %d): %r"
                    % (rel, len(rendered), LINE_CAP, rendered)
                )

        symptoms = d.get("symptoms")
        if symptoms is not None:
            if not isinstance(symptoms, list):
                rep.error("%s: symptoms must be a list" % rel)
                symptoms = []
            if len(symptoms) < 1:
                rep.error("%s: needs at least one symptom" % rel)
            greppable = False
            for sym in symptoms:
                if not isinstance(sym, str):
                    rep.error("%s: symptom %r is not a string" % (rel, sym))
                    continue
                if len(sym) > SYMPTOM_CAP:
                    rep.error(
                        "%s: symptom is %d chars (cap %d): %r"
                        % (rel, len(sym), SYMPTOM_CAP, sym)
                    )
                if is_greppable(sym):
                    greppable = True
                low = sym.lower()
                for word, rx in zip(FIX_VOCABULARY, FIX_VOCABULARY_RE):
                    if rx.search(low):
                        rep.warn(
                            "%s: symptom uses fix vocabulary %r (describe what was "
                            "seen, not the remedy): %r" % (rel, word, sym)
                        )
            if symptoms and not greppable:
                rep.error(
                    "%s: no symptom contains a literal greppable string "
                    "(quoted text, an identifier, a number or a path)" % rel
                )

        src = d.get("source")
        if src is not None and src not in SOURCES:
            rep.error("%s: source %r not in %s" % (rel, src, sorted(SOURCES)))

        dur = d.get("durability")
        if dur is not None and dur not in DURABILITIES:
            rep.error("%s: durability %r not in %s" % (rel, dur, sorted(DURABILITIES)))

        tc = d.get("ticket_confidence")
        if tc is not None and tc not in TICKET_CONFIDENCE:
            rep.error(
                "%s: ticket_confidence %r not in %s" % (rel, tc, sorted(TICKET_CONFIDENCE))
            )

        nc = d.get("nominate_canon")
        if nc is not None and not isinstance(nc, bool):
            rep.error("%s: nominate_canon must be true or false" % rel)

        # Maintenance routing: a fact declares either a re-check or why none is possible.
        # Both set is ambiguous and is an error; neither is the backlog and only warns, so
        # the facts written before this field existed keep linting clean.
        has_verify = bool(str(d.get("verify") or "").strip())
        has_unverifiable = bool(str(d.get("unverifiable") or "").strip())
        if has_verify and has_unverifiable:
            rep.error("%s: verify: and unverifiable: are mutually exclusive" % rel)
        elif not has_verify and not has_unverifiable:
            rep.warn(
                "%s: neither verify: nor unverifiable: is set - /kb-maintain cannot route "
                "this fact" % rel
            )

        for key in d:
            if key not in KNOWN_KEYS:
                rep.warn("%s: unknown frontmatter key %r" % (rel, key))

        if not f.body.strip():
            rep.warn("%s: empty body (the full method belongs in the body)" % rel)

        if rel in new_paths and INSTANCE_MARKER not in f.body:
            hit = INSTANCE_RE.search("%s\n%s" % (d.get("claim") or "", f.body))
            if hit:
                rep.error(
                    "%s: names one stack instance (%r); say 'the database service', "
                    "'$APP_BASE_URL' or 'the active profile's compose project', or add %s "
                    "to the body if the fact is really about one stack"
                    % (rel, hit.group(0), INSTANCE_MARKER)
                )


def _check_enum(rep, where, row, idx, key, allowed, required=False):
    if key not in row or row.get(key) is None:
        if required:
            rep.error("%s row %d: missing `%s`" % (where, idx, key))
        return
    if row[key] not in allowed:
        rep.error("%s row %d: %s %r not in %s" % (where, idx, key, row[key], sorted(allowed)))


def lint_rows(root: str, rep: Report) -> None:
    targets = [
        (os.path.join(root, "ledger.jsonl"), "ledger"),
        (os.path.join(root, "lifecycle.jsonl"), "lifecycle"),
    ]
    for p in kblib.stats_files(root):
        targets.append((p, "stats"))

    for path, kind in targets:
        rows, errs = kblib.read_jsonl(path)
        for e in errs:
            rep.error(e)
        where = os.path.relpath(path, root)
        uuids = {}
        for idx, row in enumerate(rows, 1):
            uid = row.get("uuid")
            if not uid or not isinstance(uid, str):
                rep.error("%s row %d: missing `uuid`" % (where, idx))
            elif uid in uuids:
                rep.error(
                    "%s row %d: duplicate uuid %s (also row %d)" % (where, idx, uid, uuids[uid])
                )
            else:
                uuids[uid] = idx
            if not row.get("ts"):
                rep.warn("%s row %d: missing `ts`" % (where, idx))

            if kind == "ledger":
                _check_enum(rep, where, row, idx, "action", LEDGER_ACTIONS, required=True)
            elif kind == "lifecycle":
                if not row.get("fact"):
                    rep.error("%s row %d: missing `fact`" % (where, idx))
                _check_enum(rep, where, row, idx, "event", LIFECYCLE_EVENTS, required=True)
                _check_enum(rep, where, row, idx, "by", LIFECYCLE_BY, required=True)
                if row.get("event") == "refile" and not row.get("evidence"):
                    rep.warn("%s row %d: refile row without `evidence` (expected "
                             "'skills: [old] -> [new]')" % (where, idx))
                if row.get("event") == "reverify" and not row.get("evidence"):
                    rep.warn("%s row %d: reverify row without `evidence` (expected "
                             "\"verify: '' -> 'grep -q …'\")" % (where, idx))
            else:
                _check_enum(rep, where, row, idx, "event", STATS_EVENTS, required=True)
                _check_enum(rep, where, row, idx, "agent", STATS_AGENTS)
                _check_enum(rep, where, row, idx, "tool", STATS_TOOLS)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="lint facts and jsonl rows")
    ap.add_argument("--all", action="store_true", help="facts + rows (the default)")
    ap.add_argument("--facts", action="store_true", help="facts only")
    ap.add_argument("--rows", action="store_true", help="rows only")
    ap.add_argument("--root", default=None)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    root = kblib.kb_root(args.root)
    try:
        kblib.check_basename(root)
    except kblib.KbError as exc:
        print("lint: %s" % exc, file=sys.stderr)
        return 1

    rep = Report()
    do_facts = args.facts or args.all or not (args.facts or args.rows)
    do_rows = args.rows or args.all or not (args.facts or args.rows)
    if do_facts:
        lint_facts(root, rep)
    if do_rows:
        lint_rows(root, rep)

    for w in rep.warnings:
        print("lint: WARN %s" % w, file=sys.stderr)
    for e in rep.errors:
        print("lint: ERROR %s" % e, file=sys.stderr)
    if rep.errors:
        print("lint: %d error(s), %d warning(s)" % (len(rep.errors), len(rep.warnings)),
              file=sys.stderr)
        return 1
    if not args.quiet:
        print("lint: clean (%d warning(s))" % len(rep.warnings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
