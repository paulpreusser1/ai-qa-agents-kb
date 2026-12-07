#!/usr/bin/env python3
"""Fold lifecycle + stats + ledger into promotions/pending.md.

Headings, in order (SCHEMA.md folding rules):

  Promote: <id> -> <canon file>   one paste-ready block per candidate
  Archive proposals               0 hits in ARCHIVE_RUNS runs and no recurrence
  Index line bugs (unconfirmed)   a recurrence in a run whose stats rows never
                                  show the fact being read
  Duplicates                      near-identical index lines within one shard
  Recurrences                     ledger `recurrence` rows per fact
  Recurrences against canon files
  Non-conforming commits          commits on main touching paths outside the
                                  publish.sh stage rules (SCHEMA.md §4 publish.sh contract)
  Maintenance due                 kb-maintain older than MAINTENANCE_DAYS, or a
                                  recurrence naming a `permanent` fact

Every hit-derived number is a FLOOR. The PostToolUse hook instruments `Read`
only; a fact reached by `cat`, `grep`, `sed` or by rule auto-attach leaves no
`event: hit` row. Any heading
whose logic turns on the *absence* of hits therefore says so in its own output
and proposes; it never asserts.

Canon entries are NOT ranked, displaced or demoted by the hit count of the
fact they point at. A canon entry that works prevents the surprise that would
trigger a fact read, so zero hits there means the entry is doing its job. The
only automatic canon signal is a recurrence against a canon-pointed fact or
canon file. When a target file has no headroom the block prints the figure and
stops; the audit never nominates an entry to evict.

The one automatic state change: a recurrence against an archived fact appends
a lifecycle `unarchive` row (by: audit). A fact archived because a newer fact
supersedes it is exempt: the recurrence should name the successor, and the
block says so instead. publish.sh runs this script after it has classified the
working tree, so a row appended here rides along when lifecycle.jsonl was
already staged and otherwise lands in the next publish. Both are true appends.

Always exits 0 - the audit must never fail a run.
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import textwrap
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kblib  # noqa: E402

HEADINGS = [
    "Promote",
    "Archive proposals",
    "Index line bugs (unconfirmed)",
    "Duplicates",
    "Recurrences",
    "Recurrences against canon files",
    "Non-conforming commits",
    "Maintenance due",
]

# Thresholds. The run clock advances roughly once per ticket, so 20 runs is
# about a month of tickets before a silent fact is even *proposed* for archive.
# Chosen over 10 because hit rows undercount, so the proposal errs towards
# patience.
ARCHIVE_RUNS = 20
MAINTENANCE_DAYS = 30
ENTRY_WORDS = 90            # per canon entry
NEW_CANON_FILE_BUDGET = 1200
NEAR_DUPLICATE = 0.8
MAINTAIN_SENTINEL = "_maintain"
COMMON_CANON = "qa-workflow-common.md"
ORCHESTRATOR_CANON = "orchestrator.md"
MAX_COMMITS_LISTED = 20

# A run id as the workflow commands mint it: <TICKET>-<YYYYMMDD>-<author>
# (SCHEMA.md §2 Row schemas, run id). Build-session ids such as SETUP-20260101-jdoe carry
# no ticket number and are deliberately not runs; `run` values that are
# source paths are not runs. "unknown" is a read made outside any run.
RUN_ID_RE = re.compile(r"^([A-Z][A-Z0-9]*-\d+)-(\d{8})-([a-z0-9._-]+)$")
CANON_PATH_RE = re.compile(r"\.claude/rules/[A-Za-z0-9_./-]+\.md")


def is_run_id(value) -> bool:
    return isinstance(value, str) and bool(RUN_ID_RE.match(value))


def run_date(value) -> datetime.date | None:
    m = RUN_ID_RE.match(value or "")
    if not m:
        return None
    try:
        return datetime.datetime.strptime(m.group(2), "%Y%m%d").date()
    except ValueError:
        return None


def is_fact_id(value) -> bool:
    """A fact id is a slug; a canon file path carries `/` or ends in `.md`."""
    return isinstance(value, str) and "/" not in value and not value.endswith(".md")


def parse_ts(value) -> datetime.datetime | None:
    """ISO timestamps with `Z` or an offset. None when unparsable."""
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


def word_count(text: str) -> int:
    return len(text.split())


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def load_canon_budget():
    """Import bin/canon-budget.py (hyphenated name) so there is one budget implementation."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "canon-budget.py")
    spec = importlib.util.spec_from_file_location("canon_budget", path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def find_rules_dir(explicit: str | None, root: str) -> str | None:
    """`--rules-dir`, else $CLAUDE_PROJECT_DIR/.claude/rules, else the sibling checkout."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    proj = os.environ.get("CLAUDE_PROJECT_DIR")
    if proj:
        candidates.append(os.path.join(proj, ".claude", "rules"))
    candidates.append(os.path.join(os.path.dirname(root), "ai-qa-agents", ".claude", "rules"))
    for c in candidates:
        if os.path.isdir(c):
            return os.path.abspath(c)
    return None


def git_author(root: str) -> str:
    try:
        out = subprocess.run(["git", "-C", root, "config", "user.email"],
                             capture_output=True, text=True, timeout=5)
        email = out.stdout.strip()
        if email:
            return email.split("@", 1)[0]
    except (OSError, subprocess.SubprocessError):
        pass
    return "audit"


def current_run(root: str) -> str:
    p = os.path.join(root, ".current-run")
    try:
        with open(p, encoding="utf-8") as fh:
            rid = fh.readline().strip()
            return rid or "audit"
    except OSError:
        return "audit"


# --------------------------------------------------------------------------
# paste text
# --------------------------------------------------------------------------

def first_prose_paragraph(body: str) -> str:
    """The first paragraph of the body that is prose: not a heading, table,
    code fence, quote or list. Lines are joined with single spaces."""
    blocks = re.split(r"\n\s*\n", body.strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.strip().split("\n") if ln.strip()]
        if not lines:
            continue
        first = lines[0]
        if first.startswith(("#", "|", "```", ">", "- ", "* ", "1. ")):
            continue
        return " ".join(lines)
    return ""


def wrap_entry(text: str, width: int = 96) -> str:
    """Canon files wrap bullets at ~96 columns with a two-space continuation."""
    return textwrap.fill(text, width=width, subsequent_indent="  ",
                         break_long_words=False, break_on_hyphens=False)


RESTATES = 0.5   # token Jaccard above which the first paragraph just repeats the claim


def paste_text(fact: kblib.Fact) -> tuple[str, int, str]:
    """Return (text, words, note). Claim in bold, first prose paragraph, then
    the pointer. The paragraph is dropped, and the note says why, when it only
    restates the claim or when the whole would exceed ENTRY_WORDS - the block
    must always carry literal text that fits."""
    claim = str(fact.data.get("claim") or "").strip()
    if claim and claim[-1] not in ".!?":
        claim += "."
    pointer = "Full method: fact `%s`." % fact.id
    short = re.sub(r"\s+", " ", "- **%s** %s" % (claim, pointer)).strip()
    para = first_prose_paragraph(fact.body)
    if not para:
        return wrap_entry(short), word_count(short), ""
    if kblib.jaccard(kblib.tokens(claim), kblib.tokens(para)) >= RESTATES:
        return wrap_entry(short), word_count(short), "first body paragraph dropped: it restates the claim"
    full = re.sub(r"\s+", " ", "- **%s** %s %s" % (claim, para, pointer)).strip()
    words = word_count(full)
    if words <= ENTRY_WORDS:
        return wrap_entry(full), words, ""
    note = ("first body paragraph dropped: the full form would be %d words against the "
            "%d-word entry budget" % (words, ENTRY_WORDS))
    return wrap_entry(short), word_count(short), note


# --------------------------------------------------------------------------
# the fold
# --------------------------------------------------------------------------

class Fold:
    """Everything derivable from the committed rows. Nothing is stored except
    the automatic `unarchive` row described in the module docstring."""

    def __init__(self, root: str, rules_dir: str | None = None, apply_unarchive: bool = True):
        self.root = root
        self.rules_dir = find_rules_dir(rules_dir, root)
        self.team_mode = os.environ.get("KB_TEAM_MODE") == "1"
        self.facts, self.fact_errors = kblib.load_facts(root)
        self.by_id = {f.id: f for f in self.facts if f.id}
        self.known_skills = set(kblib.known_skills(root)) if os.path.exists(
            os.path.join(root, "bin", "skills.txt")) else set()
        self.lifecycle, _ = kblib.read_jsonl(os.path.join(root, "lifecycle.jsonl"))
        self.ledger, _ = kblib.read_jsonl(os.path.join(root, "ledger.jsonl"))
        self.stats = []
        for p in kblib.stats_files(root):
            rows, _ = kblib.read_jsonl(p)
            self.stats.extend(rows)

        self._fold_stats()
        self._fold_ledger()
        self.unarchived: list[str] = []
        if apply_unarchive:
            self._apply_unarchive()
        self._fold_lifecycle()

    # ------------------------------------------------------------ folding
    def _fold_stats(self):
        # hits per fact: the distinct run_ids and authors that produced them.
        # `unknown` is a read outside any run - a hit, but not a run.
        self.hits: dict[str, set] = {}
        self.hit_authors: dict[str, set] = {}
        self.hit_rows: dict[str, list] = {}
        self.run_ids: set = set()
        for row in self.stats:
            rid = row.get("run_id")
            if is_run_id(rid):
                self.run_ids.add(rid)
            if row.get("event") != "hit":
                continue
            fid = row.get("fact")
            if not fid:
                continue
            self.hits.setdefault(fid, set()).add(rid or "unknown")
            if row.get("author"):
                self.hit_authors.setdefault(fid, set()).add(row["author"])
            self.hit_rows.setdefault(fid, []).append(row)
        self.run_dates = {rid: run_date(rid) for rid in self.run_ids}

    def _fold_ledger(self):
        # Only `target` is the subject of a recurrence row; `dedupe_checked`
        # lists what it was compared against and must not be credited. A
        # canon file path as target is folded separately: a recurrence against
        # a canon file is the one automatic signal about that canon entry.
        self.recurrences: dict[str, int] = {}
        self.recurrence_rows: dict[str, list] = {}
        self.canon_recurrences: dict[str, int] = {}
        self.index_flags: list[dict] = []
        for row in self.ledger:
            action = row.get("action")
            target = row.get("target")
            if action == "flag" and isinstance(target, str) and target.startswith("index/"):
                self.index_flags.append(row)
            if action != "recurrence" or not target:
                continue
            if is_fact_id(target):
                self.recurrences[target] = self.recurrences.get(target, 0) + 1
                self.recurrence_rows.setdefault(target, []).append(row)
            else:
                self.canon_recurrences[target] = self.canon_recurrences.get(target, 0) + 1

    def _fold_lifecycle(self):
        self.state = kblib.fold_lifecycle(self.lifecycle, self.facts)
        self.active = [f for f in self.facts if kblib.state_of(f.id, self.state) != "archived"]
        self.archived = [f for f in self.facts if kblib.state_of(f.id, self.state) == "archived"]

        # canon-pointed = last of promote/demote is promote; the file from evidence
        self.canon_file: dict[str, str] = {}
        self.maintain_ts = None
        for row in self.lifecycle:
            fid, event = row.get("fact"), row.get("event")
            if fid == MAINTAIN_SENTINEL and event == "confirm":
                ts = parse_ts(row.get("ts"))
                if ts and (self.maintain_ts is None or ts > self.maintain_ts):
                    self.maintain_ts = ts
                continue
            if event == "promote":
                m = CANON_PATH_RE.search(str(row.get("evidence") or ""))
                self.canon_file[fid] = m.group(0) if m else "canon"
            elif event == "demote":
                self.canon_file.pop(fid, None)

        # superseded facts: a `supersedes:` pointer on a newer fact, or a
        # lifecycle `supersede` row naming the old one
        self.superseded_by: dict[str, str] = {}
        for f in self.facts:
            sup = f.data.get("supersedes")
            for old in (sup if isinstance(sup, list) else [sup]):
                if old:
                    self.superseded_by[str(old)] = f.id
        for row in self.lifecycle:
            if row.get("event") == "supersede" and row.get("fact"):
                self.superseded_by.setdefault(row["fact"], "?")

    def _last_state_ts(self, fid: str) -> datetime.datetime | None:
        last = None
        for row in self.lifecycle:
            if row.get("fact") != fid:
                continue
            if row.get("event") in kblib.LIFECYCLE_EVENTS - kblib.STATE_NEUTRAL_EVENTS:
                ts = parse_ts(row.get("ts"))
                if ts and (last is None or ts > last):
                    last = ts
        return last

    def _apply_unarchive(self):
        """A recurrence newer than the last archiving event on a fact that is
        archived by lifecycle (not by supersession) appends an `unarchive` row."""
        state = kblib.fold_lifecycle(self.lifecycle, self.facts)
        superseded = set()
        for f in self.facts:
            sup = f.data.get("supersedes")
            for old in (sup if isinstance(sup, list) else [sup]):
                if old:
                    superseded.add(str(old))
        for row in self.lifecycle:
            if row.get("event") == "supersede" and row.get("fact"):
                superseded.add(row["fact"])

        new_rows = []
        for fid, rows in sorted(self.recurrence_rows.items()):
            if kblib.state_of(fid, state) != "archived" or fid in superseded:
                continue
            last = self._last_state_ts(fid)
            trigger = None
            for r in rows:
                ts = parse_ts(r.get("ts"))
                if ts and (last is None or ts > last):
                    trigger = r
                    break
            if trigger is None:
                continue
            new_rows.append({
                "uuid": str(uuid.uuid4()),
                "ts": kblib.now_iso(),
                "run_id": current_run(self.root),
                "author": git_author(self.root),
                "fact": fid,
                "event": "unarchive",
                "by": "audit",
                "evidence": "recurrence %s at %s (run %s) against an archived fact" % (
                    trigger.get("uuid"), trigger.get("ts"),
                    trigger.get("run_id") or trigger.get("run") or "unknown"),
            })
        if not new_rows:
            return
        path = os.path.join(self.root, "lifecycle.jsonl")
        with open(path, "a", encoding="utf-8") as fh:
            for r in new_rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        self.lifecycle.extend(new_rows)
        self.unarchived = [r["fact"] for r in new_rows]

    # ----------------------------------------------------------- derived
    def confirmed(self) -> list[str]:
        """`confirmed` = hits in >= 2 distinct run_ids (>= 2 authors when
        KB_TEAM_MODE=1). `unknown` is not a run. Derived, never stored."""
        out = []
        for fid, runs in self.hits.items():
            if self.team_mode:
                if len(self.hit_authors.get(fid, ())) >= 2:
                    out.append(fid)
            elif len(runs - {"unknown", None}) >= 2:
                out.append(fid)
        return sorted(out)

    def runs_since(self, fact: kblib.Fact) -> tuple[int, str]:
        """Strict runs that could have read the fact: dated on or after the
        fact's first_seen_run and not that run itself. Facts with no dated
        first_seen_run (imported facts) count every run."""
        first = str(fact.data.get("first_seen_run") or "")
        since = run_date(first)
        if since is None:
            return len(self.run_ids), "start"
        n = sum(1 for rid, d in self.run_dates.items()
                if rid != first and d is not None and d >= since)
        return n, since.isoformat()

    def canon_target(self, fact: kblib.Fact) -> tuple[str | None, str, list[str]]:
        """(relative canon path, reason, alternatives).

        A fact's `skills:` list decides which shards carry it, so it also
        decides where its canon entry belongs:
          - `orchestrator` among the skills -> orchestrator.md. The rule is
            one the orchestrator honours while writing prompts and baselines,
            whatever else reads the fact.
          - exactly one skill -> skills/<skill>.md.
          - several skills -> qa-workflow-common.md, the file every subagent
            loads. The per-skill files are listed as alternatives because the
            human, not the fold, knows which audience the entry is for.
          - no skill from bin/skills.txt -> no target; the block says so.
        """
        skills = [s for s in fact.skills() if s in self.known_skills]
        if not skills:
            return None, "fact lists no skill from bin/skills.txt", []
        alternatives = ["skills/%s.md" % s for s in skills if s != "orchestrator"]
        if "orchestrator" in skills:
            return ORCHESTRATOR_CANON, "`orchestrator` is among its skills", alternatives
        if len(skills) == 1:
            return "skills/%s.md" % skills[0], "its only skill", []
        return COMMON_CANON, "%d skills, no single audience" % len(skills), alternatives

    def budget_of(self, rel: str) -> dict:
        """Budget figures for a canon file, via canon-budget.py. A file that
        does not exist yet gets the default budget and full headroom."""
        if self.rules_dir is None:
            return {"error": "canon dir not found (set CLAUDE_PROJECT_DIR or --rules-dir)"}
        path = os.path.join(self.rules_dir, rel)
        if not os.path.exists(path):
            return {"path": path, "tokens": 0, "budget": NEW_CANON_FILE_BUDGET,
                    "headroom": NEW_CANON_FILE_BUDGET, "missing": True, "error": None}
        mod = load_canon_budget()
        if mod is None:
            return {"error": "canon-budget.py not importable"}
        res = mod.check_file(path)
        res["missing"] = False
        return res

    # ---------------------------------------------------------- headings
    def promotion_blocks(self) -> list[str]:
        confirmed = set(self.confirmed())
        blocks = []
        for f in self.active:
            if not f.id or f.id in self.canon_file:
                continue
            nominated = f.data.get("nominate_canon") is True
            earned = f.id in confirmed and bool(self.recurrences.get(f.id))
            if not (nominated or earned):
                continue
            blocks.append(self._promotion_block(f, nominated))
        return blocks

    def _promotion_block(self, f: kblib.Fact, nominated: bool) -> str:
        target, reason, alternatives = self.canon_target(f)
        heading = "## Promote: %s → %s" % (
            f.id, ".claude/rules/%s" % target if target else "(no target)")

        runs = sorted(r for r in self.hits.get(f.id, set()) if r and r != "unknown")
        outside = sum(1 for r in self.hit_rows.get(f.id, []) if (r.get("run_id") or "unknown") == "unknown")
        ev = "retrieved in %d run%s" % (len(runs), "" if len(runs) == 1 else "s")
        if runs:
            ev += " (%s)" % ", ".join(runs)
        if outside:
            ev += " + %d read%s outside a run" % (outside, "" if outside == 1 else "s")
        ev += "; hit rows are a floor (`Read` only)"
        rec_rows = self.recurrence_rows.get(f.id, [])
        rec = "%d recurrence%s" % (len(rec_rows), "" if len(rec_rows) == 1 else "s")
        if rec_rows:
            rec += " (%s)" % ", ".join(sorted(str(r.get("ts") or "")[:10] for r in rec_rows))
        if nominated:
            nom = "capture-learnings set `nominate_canon: true`; first seen %s" % (
                f.data.get("first_seen_run") or "n/a")
        else:
            nom = "confirmed (hits in %d runs) plus a recurrence" % len(runs)
        observed = f.data.get("observed_on") or "n/a"
        ticket = f.data.get("ticket") or "n/a"

        text, words, note = paste_text(f)
        entry_tokens = estimate_tokens(text + "\n")

        lines = [heading, ""]
        lines.append("Evidence:  %s" % ev)
        lines.append("           %s" % rec)
        lines.append("Nominated: %s" % nom)
        lines.append("Author:    %s   Observed on: %s   Ticket: %s"
                     % (f.data.get("author") or "n/a", observed, ticket))
        lines.append("Body:      facts/%s/%s.md" % (f.scope_dir, f.id))
        if target:
            tline = "Target:    .claude/rules/%s (default: %s)" % (target, reason)
        else:
            tline = "Target:    none - %s. Give the fact a skill (a `refile` row) and re-run the audit." % reason
        lines.append(tline)
        if alternatives:
            alts = []
            for a in alternatives:
                b = self.budget_of(a)
                if b.get("error"):
                    alts.append("%s (headroom unknown)" % a)
                elif b.get("missing"):
                    alts.append("%s (new file, headroom %d)" % (a, b["headroom"]))
                else:
                    alts.append("%s (headroom %d)" % (a, b["headroom"]))
            lines.append("           alternatives: %s" % "; ".join(alts))
        lines.append("")
        lines.append("Paste this (%d words, budget %d), then add `%s` to the target's `kb_facts:` and "
                     "append a lifecycle `promote` row through publish.sh:" % (words, ENTRY_WORDS, f.id))
        if note:
            lines.append("(%s)" % note)
        lines.append("")
        lines.append(text)
        lines.append("")
        if target:
            b = self.budget_of(target)
            if b.get("error"):
                lines.append("Target file budget: unknown - %s." % b["error"])
            elif b.get("missing"):
                lines.append("Target file does not exist yet: create it with `budget_tokens: %d`; this entry needs "
                             "~%d tokens. FITS." % (NEW_CANON_FILE_BUDGET, entry_tokens))
            else:
                verdict = "FITS." if entry_tokens <= b["headroom"] else (
                    "DOES NOT FIT. Making room is a human decision; the audit proposes no eviction.")
                lines.append("Target file is at %d / %d tokens - %d tokens of headroom; this entry needs ~%d. %s"
                             % (b["tokens"], b["budget"], b["headroom"], entry_tokens, verdict))
        return "\n".join(lines)

    def archive_proposals(self) -> list[str]:
        clock = len(self.run_ids)
        out = ["Clock: %d of %d runs (strict run ids in stats/*.jsonl). Hit rows instrument `Read` only, "
               "so 0 hits is a floor: confirm the fact really went unread before archiving. Canon-pointed "
               "facts are exempt (their hit count is structurally near zero)." % (clock, ARCHIVE_RUNS)]
        found = []
        for f in self.active:
            if not f.id or f.id in self.canon_file:
                continue
            if self.hits.get(f.id) or self.recurrences.get(f.id):
                continue
            n, since = self.runs_since(f)
            if n >= ARCHIVE_RUNS:
                found.append("facts/%s/%s.md | 0 hits in %d runs since %s | proposal only"
                             % (f.scope_dir, f.id, n, since))
        if found:
            out.extend(sorted(found))
        else:
            out.append("(none - no active fact has reached %d unread runs)" % ARCHIVE_RUNS)
        return out

    def index_line_bugs(self) -> list[str]:
        out = ["Unconfirmed. A recurrence in a run whose stats rows never show the fact being read "
               "*may* mean the index line did not match what the agent saw. It may equally mean the "
               "fact was read by `cat`/`grep` or auto-attach, which leave no row. Check by hand; the "
               "remedy for a wording miss is a superseding fact, for a routing miss a `refile` row."]
        found = []
        for fid, rows in sorted(self.recurrence_rows.items()):
            f = self.by_id.get(fid)
            for r in rows:
                rid = r.get("run_id")
                if not rid:
                    continue
                read_in_run = any((h.get("run_id") or "unknown") == rid for h in self.hit_rows.get(fid, []))
                if read_in_run:
                    continue
                shards = ", ".join(f.skills()) if f else "?"
                found.append("%s | recurred in %s with no hit row in that run | shards: %s"
                             % (fid, rid, shards))
        for r in self.index_flags:
            entry = re.sub(r"\s+", " ", str(r.get("entry") or ""))[:140]
            found.append("%s | flagged by %s in %s | %s"
                         % (r.get("target"), r.get("skill") or "capture-learnings",
                            r.get("run_id") or "?", entry))
        if found:
            out.extend(found)
        else:
            out.append("(none)")
        return out

    def duplicates(self) -> list[str]:
        by_shard: dict[str, list[tuple[str, set]]] = {}
        for f in self.active:
            if not f.id:
                continue
            toks = kblib.tokens(str(f.data.get("index_line") or ""))
            for s in f.skills():
                by_shard.setdefault(s, []).append((f.id, toks))
            if f.data.get("scope") == "codebase":
                by_shard.setdefault("codebase", []).append((f.id, toks))
        out = []
        for shard, items in sorted(by_shard.items()):
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    score = kblib.jaccard(items[i][1], items[j][1])
                    if score >= NEAR_DUPLICATE:
                        out.append("%s | %s ~ %s | jaccard %.2f" % (shard, items[i][0], items[j][0], score))
        return out

    def recurrence_lines(self) -> list[str]:
        out = []
        for fid, n in sorted(self.recurrences.items()):
            notes = []
            if fid in self.canon_file:
                notes.append("canon-pointed → %s: the one automatic canon signal, read the entry"
                             % self.canon_file[fid])
            if fid in self.unarchived:
                notes.append("was archived; UNARCHIVED by audit (lifecycle row appended)")
            elif fid in self.superseded_by:
                notes.append("superseded by %s; the recurrence should name the successor"
                             % self.superseded_by[fid])
            elif kblib.state_of(fid, self.state) == "archived":
                notes.append("archived; recurrence predates the archive, no automatic change")
            f = self.by_id.get(fid)
            if f is None:
                notes.append("no such fact file")
            elif f.data.get("durability") == "permanent":
                notes.append("permanent → maintenance due")
            out.append("%s | %d%s" % (fid, n, (" | " + "; ".join(notes)) if notes else ""))
        return out

    def non_conforming_commits(self) -> list[str]:
        """Commits on main whose paths fall outside the publish.sh stage rules:
        A under facts/, A of an author's stats/<author>.jsonl, M on a row file,
        M under facts/ only alongside a lifecycle.jsonl change in the same
        commit."""
        try:
            proc = subprocess.run(
                ["git", "-C", self.root, "log", "main", "--date=short",
                 "--format=@@%h %ad %s", "--name-status"],
                capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            return ["(git history not readable: %s)" % exc]
        if proc.returncode != 0:
            return ["(git history not readable: %s)" % proc.stderr.strip().split("\n")[0]]

        commits: list[tuple[str, list[tuple[str, str]]]] = []
        for line in proc.stdout.split("\n"):
            if line.startswith("@@"):
                commits.append((line[2:], []))
            elif line.strip() and commits:
                parts = line.split("\t")
                if len(parts) >= 2:
                    commits[-1][1].append((parts[0][:1], parts[-1]))

        found = []
        for header, changes in commits:
            touched = {p for _s, p in changes}
            offending = []
            for status, path in changes:
                ok = False
                if status == "A" and path.startswith("facts/") and path.endswith(".md"):
                    ok = True
                elif status == "A" and re.fullmatch(r"stats/[^/]+\.jsonl", path):
                    ok = True   # an author's first run creates their stats file
                elif status == "M" and (path in ("ledger.jsonl", "lifecycle.jsonl")
                                        or re.fullmatch(r"stats/[^/]+\.jsonl", path)):
                    ok = True
                elif status == "M" and path.startswith("facts/") and "lifecycle.jsonl" in touched:
                    ok = True
                if not ok:
                    offending.append(path)
            if offending:
                shown = ", ".join(offending[:4]) + (", …" if len(offending) > 4 else "")
                found.append("%s | %d path%s: %s" % (header, len(offending),
                                                     "" if len(offending) == 1 else "s", shown))
        if len(found) > MAX_COMMITS_LISTED:
            rest = len(found) - MAX_COMMITS_LISTED
            found = found[:MAX_COMMITS_LISTED] + ["(… %d older commit%s not listed)" % (rest, "" if rest == 1 else "s")]
        return found

    def maintenance_due(self) -> list[str]:
        out = []
        now = datetime.datetime.now(datetime.timezone.utc)
        if self.maintain_ts is None:
            out.append("kb-maintain has never run (no `%s` confirm row)" % MAINTAIN_SENTINEL)
        else:
            age = (now - self.maintain_ts).days
            if age > MAINTENANCE_DAYS:
                out.append("last kb-maintain %s, %d days ago (limit %d)"
                           % (self.maintain_ts.date().isoformat(), age, MAINTENANCE_DAYS))
        for fid, n in sorted(self.recurrences.items()):
            f = self.by_id.get(fid)
            if f is not None and f.data.get("durability") == "permanent":
                out.append("%s | recurrence names a permanent fact (%d)" % (fid, n))
        return out

    def sections(self) -> dict:
        return {
            "Promote": self.promotion_blocks(),
            "Archive proposals": self.archive_proposals(),
            "Index line bugs (unconfirmed)": self.index_line_bugs(),
            "Duplicates": self.duplicates(),
            "Recurrences": self.recurrence_lines(),
            "Recurrences against canon files": [
                "%s | %d" % (path, n) for path, n in sorted(self.canon_recurrences.items())
            ],
            "Non-conforming commits": self.non_conforming_commits(),
            "Maintenance due": self.maintenance_due(),
        }

    def render(self) -> str:
        out = ["# Promotions and audit proposals", "",
               "_Generated by bin/audit.py - do not edit._", "",
               "Run clock: %d strict run ids in stats/*.jsonl. Every hit-derived number below is a "
               "floor: only `Read` is instrumented." % len(self.run_ids), ""]
        sections = self.sections()
        for heading in HEADINGS:
            rows = sections.get(heading) or []
            if heading == "Promote":
                if rows:
                    for block in rows:
                        out.append(block)
                        out.append("")
                else:
                    out.extend(["## Promote", "", "(none)", ""])
                continue
            out.append("## %s" % heading)
            out.append("")
            if rows:
                out.extend(rows)
            else:
                out.append("(none)")
            out.append("")
        out.append("---")
        out.append("")
        out.append("facts: %d active, %d archived" % (len(self.active), len(self.archived)))
        out.append("stats rows: %d" % len(self.stats))
        out.append("ledger rows: %d" % len(self.ledger))
        out.append("lifecycle rows: %d" % len(self.lifecycle))
        out.append("distinct run_ids: %d" % len(self.run_ids))
        out.append("canon dir: %s" % (self.rules_dir or "not found"))
        if self.team_mode:
            out.append("KB_TEAM_MODE=1: confirmed needs two authors")
        out.append("generated: %s" % kblib.now_iso())
        return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="fold the KB rows into promotions/pending.md")
    ap.add_argument("--quiet", action="store_true", help="write the file, print nothing")
    ap.add_argument("--root", default=None)
    ap.add_argument("--rules-dir", default=None,
                    help="the .claude/rules directory holding the canon files "
                         "(default: $CLAUDE_PROJECT_DIR/.claude/rules)")
    ap.add_argument("--no-unarchive", action="store_true",
                    help="report only; do not append the automatic unarchive row")
    args = ap.parse_args(argv)

    root = kblib.kb_root(args.root)
    try:
        kblib.check_basename(root)
    except kblib.KbError as exc:
        print("audit: %s" % exc, file=sys.stderr)
        return 0

    fold = Fold(root, rules_dir=args.rules_dir, apply_unarchive=not args.no_unarchive)
    text = fold.render()
    os.makedirs(os.path.join(root, "promotions"), exist_ok=True)
    with open(os.path.join(root, "promotions", "pending.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    if not args.quiet:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
