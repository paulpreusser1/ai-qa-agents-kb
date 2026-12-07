"""Shared helpers: build a throwaway KB in a temp dir and run bin/ against it."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "bin"))


def fact_text(
    fid="example-fact",
    scope="workflow",
    skills=("functional-test",),
    index_line=None,
    symptoms=None,
    claim="A zero-row result proves nothing without a positive control",
    author="jdoe",
    source="migration",
    durability="permanent",
    extra=None,
    body="# Example\n\nFull method lives here.\n",
    drop=(),
):
    if index_line is None:
        index_line = "zero rows returned; counts sum but both look wrong"
    if symptoms is None:
        symptoms = ["filter returned zero rows", "total-count attribute disagrees"]
    fields = [
        ("id", fid),
        ("scope", scope),
        ("skills", "[%s]" % ", ".join(skills)),
        ("index_line", json.dumps(index_line)),
        ("symptoms", None),
        ("claim", json.dumps(claim)),
        ("author", author),
        ("source", source),
        ("durability", durability),
    ]
    lines = ["---"]
    for key, value in fields:
        if key in drop:
            continue
        if key == "symptoms":
            lines.append("symptoms:")
            for s in symptoms:
                lines.append("  - %s" % json.dumps(s))
        else:
            lines.append("%s: %s" % (key, value))
    for key, value in (extra or {}).items():
        lines.append("%s: %s" % (key, value))
    lines.append("---")
    return "\n".join(lines) + "\n" + body


def row(**kw):
    r = {"uuid": str(uuid.uuid4()), "ts": "2026-01-04T12:00:00Z"}
    r.update(kw)
    return json.dumps(r, ensure_ascii=False)


class TempKB:
    """A throwaway repo whose toplevel basename is ai-qa-agents-kb."""

    def __init__(self, git=False):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self._tmp.name, "ai-qa-agents-kb")
        for d in ("bin", "facts/workflow", "facts/codebase", "stats", "index", "promotions", "tests"):
            os.makedirs(os.path.join(self.root, d), exist_ok=True)
        for name in sorted(os.listdir(os.path.join(REPO, "bin"))):
            src = os.path.join(REPO, "bin", name)
            if os.path.isdir(src):
                continue
            shutil.copy2(src, os.path.join(self.root, "bin", name))
        shutil.copy2(os.path.join(REPO, ".gitignore"), os.path.join(self.root, ".gitignore"))
        shutil.copy2(os.path.join(REPO, ".gitattributes"), os.path.join(self.root, ".gitattributes"))
        self.write("ledger.jsonl", "")
        self.write("lifecycle.jsonl", "")
        if git:
            self.git_init()

    # ---------------------------------------------------------------- files
    def path(self, rel):
        return os.path.join(self.root, rel)

    def write(self, rel, text):
        p = self.path(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def append(self, rel, text):
        with open(self.path(rel), "a", encoding="utf-8") as fh:
            fh.write(text)

    def read(self, rel):
        with open(self.path(rel), "r", encoding="utf-8") as fh:
            return fh.read()

    def add_fact(self, fid, scope="workflow", **kw):
        return self.write(
            "facts/%s/%s.md" % (scope, fid), fact_text(fid=fid, scope=scope, **kw)
        )

    # ------------------------------------------------------------------ git
    def git(self, *args):
        return subprocess.run(
            ["git", "-C", self.root] + list(args),
            capture_output=True, text=True,
        )

    def git_init(self):
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True,
                       capture_output=True, text=True)
        self.git("config", "user.email", "jdoe@example.com")
        self.git("config", "user.name", "Jane Doe")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", "/dev/null")
        self.git("add", "--", ".gitignore", ".gitattributes", "ledger.jsonl", "lifecycle.jsonl", "bin")
        self.git("commit", "-q", "-m", "scaffold")

    def clone(self, url, email="asmith@example.com", name="Jane Doe", subdir="other"):
        """A second working copy of `url`, also named ai-qa-agents-kb, with its
        own identity; returns its root."""
        other = os.path.join(os.path.dirname(self.root), subdir, "ai-qa-agents-kb")
        os.makedirs(os.path.dirname(other), exist_ok=True)
        subprocess.run(["git", "clone", "-q", url, other], check=True,
                       capture_output=True, text=True)
        for key, value in (("user.email", email), ("user.name", name),
                           ("commit.gpgsign", "false"), ("core.hooksPath", "/dev/null")):
            subprocess.run(["git", "-C", other, "config", key, value], check=True,
                           capture_output=True, text=True)
        return other

    # ---------------------------------------------------------------- procs
    def run(self, *args, **kw):
        env = dict(os.environ)
        env.update(kw.pop("env", {}) or {})
        cwd = kw.pop("cwd", None) or self.root
        return subprocess.run(
            list(args), cwd=cwd, capture_output=True, text=True, env=env
        )

    def reindex(self, *args):
        return self.run(sys.executable, self.path("bin/reindex.py"), *args)

    def lint(self, *args):
        return self.run(sys.executable, self.path("bin/lint.py"), *args)

    def audit(self, *args):
        return self.run(sys.executable, self.path("bin/audit.py"), *args)

    def publish(self, **kw):
        return self.run("bash", self.path("bin/publish.sh"), **kw)

    def sync(self, *args):
        return self.run("bash", self.path("bin/sync.sh"), *args)

    def cleanup(self):
        self._tmp.cleanup()
