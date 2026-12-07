"""Shared helpers for the ai-qa-agents-kb scripts.

Stdlib only, so it runs in CI and on any recent Python 3 (CI uses 3.12)
without installing packages. PyYAML is not assumed, so this module carries a small, strict parser
for the flat YAML subset used by fact frontmatter (see SCHEMA.md §1 Fact schema).

Every script (reindex.py, lint.py, audit.py) imports the parser from here so
there is exactly one implementation to keep honest.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys

# --------------------------------------------------------------------------
# repo location
# --------------------------------------------------------------------------

KB_BASENAME = "ai-qa-agents-kb"


class KbError(Exception):
    """Raised for anything a caller should turn into a non-zero exit."""


def kb_root(start: str | None = None) -> str:
    """Return the KB toplevel. Defaults to the parent of bin/."""
    if start is None:
        start = os.path.dirname(os.path.abspath(__file__))
        return os.path.dirname(start)
    return os.path.abspath(start)


def check_basename(root: str) -> None:
    if os.path.basename(os.path.normpath(root)) != KB_BASENAME:
        raise KbError(
            "refusing to run: toplevel basename is %r, expected %r"
            % (os.path.basename(os.path.normpath(root)), KB_BASENAME)
        )


def now_iso() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


# --------------------------------------------------------------------------
# YAML subset parser
# --------------------------------------------------------------------------

_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(.*)$")
_INT_RE = re.compile(r"^-?\d+$")
_FLOAT_RE = re.compile(r"^-?\d+\.\d+$")


def _strip_comment(s: str) -> str:
    """Drop a trailing ``# comment`` that is not inside quotes."""
    out = []
    quote = None
    i = 0
    while i < len(s):
        ch = s[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(s):
                out.append(s[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        else:
            if ch in ("'", '"'):
                quote = ch
                out.append(ch)
            elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
                break
            else:
                out.append(ch)
        i += 1
    return "".join(out)


def _unquote(v: str) -> str:
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        inner = v[1:-1]
        if v[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
        else:
            inner = inner.replace("''", "'")
        return inner
    return v


def _split_inline_list(s: str) -> list[str]:
    parts = []
    buf = []
    quote = None
    for ch in s:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == ",":
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail or parts:
        parts.append(tail)
    return [p for p in parts if p != ""]


def scalar(v: str):
    v = v.strip()
    if v == "":
        return None
    if v in ("null", "~", "Null", "NULL"):
        return None
    if v in ("true", "True"):
        return True
    if v in ("false", "False"):
        return False
    if v.startswith("[") and v.endswith("]"):
        return [scalar(x) for x in _split_inline_list(v[1:-1])]
    if v[0] in ("'", '"'):
        return _unquote(v)
    if _INT_RE.match(v):
        return int(v)
    if _FLOAT_RE.match(v):
        return float(v)
    return v


def _dedent(lines: list[str]) -> str:
    real = [ln for ln in lines if ln.strip()]
    if not real:
        return ""
    indent = min(len(ln) - len(ln.lstrip()) for ln in real)
    out = [ln[indent:] if ln.strip() else "" for ln in lines]
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out) + ("\n" if out else "")


def parse_yaml_block(lines: list[str], where: str = "<frontmatter>") -> dict:
    """Parse the flat YAML subset described in SCHEMA.md §1 Fact schema."""
    data: dict = {}
    i = 0
    n = len(lines)
    while i < n:
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        if raw[0] in " \t":
            raise KbError("%s line %d: unexpected indentation: %r" % (where, i + 1, raw))
        m = _KEY_RE.match(raw)
        if not m:
            raise KbError("%s line %d: not a `key: value` line: %r" % (where, i + 1, raw))
        key, rest = m.group(1), m.group(2)
        if key in data:
            raise KbError("%s line %d: duplicate key %r" % (where, i + 1, key))
        rest_s = _strip_comment(rest).strip()

        if rest_s in ("|", "|-", "|+", ">", ">-"):
            block = []
            j = i + 1
            while j < n and (not lines[j].strip() or lines[j][:1] in (" ", "\t")):
                block.append(lines[j])
                j += 1
            text = _dedent(block)
            if rest_s.startswith(">"):
                text = " ".join(text.split())
            data[key] = text
            i = j
            continue

        if rest_s == "":
            items = []
            j = i + 1
            consumed = False
            while j < n:
                ln = lines[j]
                if not ln.strip() or ln.lstrip().startswith("#"):
                    j += 1
                    continue
                if ln[:1] in (" ", "\t") and ln.lstrip().startswith("- "):
                    items.append(scalar(_strip_comment(ln.lstrip()[2:])))
                    consumed = True
                    j += 1
                    continue
                if ln.startswith("- "):
                    items.append(scalar(_strip_comment(ln[2:])))
                    consumed = True
                    j += 1
                    continue
                break
            if consumed:
                data[key] = items
                i = j
                continue
            data[key] = None
            i += 1
            continue

        data[key] = scalar(rest_s)
        i += 1
    return data


def parse_frontmatter(text: str, where: str = "<file>") -> tuple[dict, str]:
    """Split ``---`` frontmatter from the body. Returns (dict, body)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise KbError("%s: file does not start with a `---` frontmatter fence" % where)
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        raise KbError("%s: frontmatter is not closed with `---`" % where)
    data = parse_yaml_block(lines[1:end], where)
    body = "\n".join(lines[end + 1:])
    return data, body


# --------------------------------------------------------------------------
# facts
# --------------------------------------------------------------------------

class Fact:
    __slots__ = ("path", "rel", "scope_dir", "data", "body")

    def __init__(self, path, rel, scope_dir, data, body):
        self.path = path
        self.rel = rel
        self.scope_dir = scope_dir
        self.data = data
        self.body = body

    @property
    def id(self):
        return self.data.get("id")

    @property
    def stem(self):
        return os.path.splitext(os.path.basename(self.path))[0]

    def skills(self):
        v = self.data.get("skills")
        if v is None:
            return []
        if isinstance(v, list):
            return [s for s in v if s]
        return [v]

    def __repr__(self):
        return "<Fact %s>" % self.rel


def fact_paths(root: str) -> list[str]:
    base = os.path.join(root, "facts")
    out = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        for fn in sorted(filenames):
            if fn.endswith(".md"):
                out.append(os.path.join(dirpath, fn))
    return sorted(out)


def load_facts(root: str) -> tuple[list[Fact], list[str]]:
    """Load every fact under facts/. Returns (facts, parse_errors)."""
    facts = []
    errors = []
    for p in fact_paths(root):
        rel = os.path.relpath(p, root)
        parts = rel.split(os.sep)
        scope_dir = parts[1] if len(parts) > 2 else ""
        try:
            with open(p, "r", encoding="utf-8") as fh:
                text = fh.read()
            data, body = parse_frontmatter(text, rel)
        except KbError as exc:
            errors.append(str(exc))
            continue
        except OSError as exc:
            errors.append("%s: %s" % (rel, exc))
            continue
        facts.append(Fact(p, rel, scope_dir, data, body))
    return facts, errors


# --------------------------------------------------------------------------
# jsonl rows
# --------------------------------------------------------------------------

def read_jsonl(path: str) -> tuple[list[dict], list[str]]:
    """Return (rows, errors). Missing file is not an error."""
    rows: list[dict] = []
    errors: list[str] = []
    if not os.path.exists(path):
        return rows, errors
    with open(path, "r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError as exc:
                errors.append("%s:%d: invalid JSON (%s)" % (path, lineno, exc))
                continue
            if not isinstance(obj, dict):
                errors.append("%s:%d: row is not a JSON object" % (path, lineno))
                continue
            rows.append(obj)
    return rows, errors


def stats_files(root: str) -> list[str]:
    d = os.path.join(root, "stats")
    if not os.path.isdir(d):
        return []
    return sorted(
        os.path.join(d, fn) for fn in os.listdir(d) if fn.endswith(".jsonl")
    )


# --------------------------------------------------------------------------
# lifecycle folding
# --------------------------------------------------------------------------

ARCHIVING_EVENTS = {"archive", "stale", "supersede"}
# Events that record something about a fact without touching its state.
# `refile`   = the fact's `skills:` list changed (SCHEMA.md §1 Fact schema).
# `reverify` = the fact's `verify:` command changed.
# Both must fall through fold_lifecycle as no-ops: an archived fact that is
# re-filed or re-verified stays archived.
STATE_NEUTRAL_EVENTS = {"refile", "reverify"}
LIFECYCLE_EVENTS = {
    "archive",
    "unarchive",
    "promote",
    "demote",
    "supersede",
    "confirm",
    "stale",
    "refile",
    "reverify",
}

# The frontmatter keys a published fact may change in place, and the lifecycle
# event each change must be accompanied by. Everything else, and the body, is
# frozen; a correction is a new fact with `supersedes:`.
#
# All three keys are *filing*, not assertion. `skills:` decides which shards
# carry the fact; `verify:` is the re-check command /kb-maintain runs, and
# `unverifiable:` is the declaration that no such command exists. None alters
# what the fact claims, and all are routinely unknowable when the fact is
# first written — a claim can only be given a check once someone knows the file
# and symbol that would prove it still holds.
#
# `verify:` and `unverifiable:` share the `reverify` event because they are one
# decision with two outcomes, and the common edit is a swap between them: a fact
# declared unverifiable gains a real check the moment an instrument appears.
MUTABLE_KEY_EVENTS = {
    "skills": "refile",
    "verify": "reverify",
    "unverifiable": "reverify",
}
MUTABLE_FACT_KEYS = set(MUTABLE_KEY_EVENTS)


def fold_lifecycle(rows: list[dict], facts: list[Fact] | None = None) -> dict:
    """Effective state per fact id. Last state-bearing event wins; default `active`.

    `archive`, `stale` and `supersede` (which names the OLD fact) archive it;
    `unarchive`, `promote`, `demote` and `confirm` return it to `active`;
    `refile` and `reverify` change nothing. A `supersedes:` pointer in the
    frontmatter of a newer fact also archives the fact it names.
    """
    state: dict[str, str] = {}
    for row in rows:
        fact = row.get("fact")
        event = row.get("event")
        if not fact or event not in LIFECYCLE_EVENTS:
            continue
        if event in STATE_NEUTRAL_EVENTS:
            continue
        state[fact] = "archived" if event in ARCHIVING_EVENTS else "active"
    if facts:
        for f in facts:
            sup = f.data.get("supersedes")
            if sup:
                targets = sup if isinstance(sup, list) else [sup]
                for t in targets:
                    if t and t not in state:
                        state[t] = "archived"
    return state


def state_of(fact_id: str, folded: dict) -> str:
    return folded.get(fact_id, "active")


# --------------------------------------------------------------------------
# fact edits (SCHEMA.md §1 Fact schema: only `skills:` and `verify:` may change in place)
# --------------------------------------------------------------------------

def _as_list(value) -> list:
    if value is None or value == "":
        return []
    return value if isinstance(value, list) else [value]


def fact_diff_kind(old_text: str, new_text: str, where: str = "<fact>") -> tuple[str, str]:
    """Classify an edit to a published fact.

    Returns (kind, detail):
      ("unchanged", "")                     byte-identical
      ("refile", "skills: [a] -> [a, b]")   only `skills:` differs
      ("reverify", "verify: '' -> 'grep …'") only `verify:` differs
      ("refile+reverify", "<both>")         both mutable keys differ
      ("frozen", "<reason>")                anything else changed - refused

    `kind` for a permitted edit is the required lifecycle event, or several
    joined by `+` — refile-check.py demands one matching row per event, so an
    edit touching both keys needs both rows and the audit trail stays exact.
    Raises KbError if either side does not parse.
    """
    if old_text == new_text:
        return "unchanged", ""
    old_fm, old_body = parse_frontmatter(old_text, where + " (committed)")
    new_fm, new_body = parse_frontmatter(new_text, where + " (working copy)")
    if old_body != new_body:
        return "frozen", "body changed"
    changed = sorted(k for k in set(old_fm) | set(new_fm) if old_fm.get(k) != new_fm.get(k))
    if not changed:
        return "frozen", "frontmatter re-formatted with no field change"
    frozen = [k for k in changed if k not in MUTABLE_FACT_KEYS]
    if frozen:
        return "frozen", "frozen field(s) changed: %s" % ", ".join(frozen)

    details, events = [], []
    for key in changed:
        events.append(MUTABLE_KEY_EVENTS[key])
        if key == "skills":
            details.append("skills: [%s] -> [%s]" % (
                ", ".join(map(str, _as_list(old_fm.get("skills")))),
                ", ".join(map(str, _as_list(new_fm.get("skills")))),
            ))
        else:
            details.append("%s: %r -> %r" % (key, old_fm.get(key) or "", new_fm.get(key) or ""))
    return "+".join(sorted(set(events))), "; ".join(details)


# --------------------------------------------------------------------------
# skills list
# --------------------------------------------------------------------------

def known_skills(root: str) -> list[str]:
    path = os.path.join(root, "bin", "skills.txt")
    with open(path, "r", encoding="utf-8") as fh:
        return [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]


# --------------------------------------------------------------------------
# misc
# --------------------------------------------------------------------------

def tokens(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def eprint(*args):
    print(*args, file=sys.stderr)
