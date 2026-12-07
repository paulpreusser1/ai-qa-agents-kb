import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kbhelpers import TempKB, fact_text, row


# git must not find an identity anywhere but the repo's own config
NO_GLOBAL_GIT = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}


def stats_row(author="asmith", fact="example-fact", run_id="PROJ-1-20260104-asmith"):
    return row(run_id=run_id, author=author, event="hit", fact=fact,
               agent="sub", tool="Read") + "\n"


class PublishCase(unittest.TestCase):
    def setUp(self):
        self.kb = TempKB(git=True)
        self.addCleanup(self.kb.cleanup)

    def add_bare_remote(self):
        bare = os.path.join(os.path.dirname(self.kb.root), "remote.git")
        self.kb.run("git", "init", "-q", "--bare", "-b", "main", bare)
        self.kb.git("remote", "add", "origin", bare)
        self.kb.git("push", "-q", "-u", "origin", "main")
        return bare


class TestPreconditions(PublishCase):
    def test_wrong_toplevel_basename_refused(self):
        kb = TempKB(git=True)
        self.addCleanup(kb.cleanup)
        wrong = os.path.join(os.path.dirname(kb.root), "some-other-repo")
        os.rename(kb.root, wrong)
        res = kb.run("bash", os.path.join(wrong, "bin", "publish.sh"),
                     cwd=os.path.dirname(wrong))
        self.assertEqual(res.returncode, 3)
        self.assertIn("toplevel basename is 'some-other-repo'", res.stderr)

    def test_wrong_branch_refused(self):
        self.kb.git("checkout", "-q", "-b", "scratch")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("branch is 'scratch'", res.stderr)

    def test_nothing_to_publish(self):
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("NOTHING_TO_PUBLISH", res.stdout)

    def test_other_publish_mode_is_refused(self):
        self.kb.add_fact("mode-fact")
        res = self.kb.publish(env={"KB_PUBLISH_MODE": "mr"})
        self.assertEqual(res.returncode, 3)
        self.assertIn("only direct mode is implemented", res.stderr)

    def test_empty_user_email_refused_before_the_sequence_runs(self):
        self.kb.git("config", "--unset", "user.email")
        self.kb.add_fact("orphan-fact")
        res = self.kb.publish(env=NO_GLOBAL_GIT)
        self.assertEqual(res.returncode, 3, res.stdout + res.stderr)
        self.assertIn("user.email is empty", res.stderr)
        self.assertFalse(os.path.exists(self.kb.path("index/ROUTER.md")))   # refused before reindex
        self.assertIn("scaffold", self.kb.git("log", "--oneline", "-1").stdout)


class TestStageRules(PublishCase):
    def test_added_fact_is_published_local_only(self):
        self.kb.add_fact("first-fact")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("LOCAL_ONLY", res.stdout)
        log = self.kb.git("log", "--oneline", "-1").stdout
        self.assertIn("kb: publish manual (1 paths)", log)
        self.assertEqual(self.kb.git("status", "--porcelain").stdout.strip(), "")

    def test_run_id_comes_from_current_run(self):
        self.kb.write(".current-run", "PROJ-123-20260104-jdoe\n")
        self.kb.add_fact("run-id-fact")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("kb: publish PROJ-123-20260104-jdoe (1 paths)",
                      self.kb.git("log", "--oneline", "-1").stdout)

    def test_current_run_is_cleared_after_a_publish(self):
        """A read before the next sync.sh must not inherit this run's id."""
        self.kb.write(".current-run", "PROJ-123-20260104-jdoe\n")
        self.kb.add_fact("clears-marker")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(os.path.exists(self.kb.path(".current-run")))

    def test_current_run_is_cleared_when_nothing_to_publish(self):
        self.kb.write(".current-run", "PROJ-123-20260104-jdoe\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("NOTHING_TO_PUBLISH", res.stdout)
        self.assertFalse(os.path.exists(self.kb.path(".current-run")))

    def test_current_run_survives_a_refusal(self):
        self.kb.write(".current-run", "PROJ-123-20260104-jdoe\n")
        self.kb.write("notes.md", "scratch\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertTrue(os.path.exists(self.kb.path(".current-run")))

    def test_appended_row_accepted(self):
        self.kb.append("ledger.jsonl", row(action="add", target="x") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("LOCAL_ONLY", res.stdout)

    def test_edited_fact_refused_with_exit_3(self):
        self.kb.add_fact("frozen-fact")
        self.assertEqual(self.kb.publish().returncode, 0)
        path = self.kb.path("facts/workflow/frozen-fact.md")
        with open(path, "a") as fh:
            fh.write("\nan edit that must never be allowed\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("REFUSED", res.stderr)
        self.assertIn("facts/workflow/frozen-fact.md", res.stderr)
        self.assertIn("write-once", res.stderr)

    # ---- `skills:` is the one mutable field --------------------------------

    def _published_fact(self, fid="refile-me", skills=("functional-test",)):
        self.kb.add_fact(fid, skills=skills)
        self.assertEqual(self.kb.publish().returncode, 0)
        return self.kb.path("facts/workflow/%s.md" % fid)

    def _refile(self, path, old, new):
        text = self.kb.read(os.path.relpath(path, self.kb.root))
        self.assertIn(old, text)
        self.kb.write(os.path.relpath(path, self.kb.root), text.replace(old, new))

    def test_skills_only_edit_with_refile_row_publishes(self):
        path = self._published_fact()
        self._refile(path, "skills: [functional-test]", "skills: [functional-test, app-navigate]")
        self.kb.append("lifecycle.jsonl", row(
            fact="refile-me", event="refile", by="human",
            evidence="skills: [functional-test] -> [functional-test, app-navigate]") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("LOCAL_ONLY", res.stdout)
        names = self.kb.git("show", "--name-only", "--pretty=format:", "HEAD").stdout
        self.assertIn("facts/workflow/refile-me.md", names)
        self.assertIn("lifecycle.jsonl", names)
        # reindex moved it between shards
        self.assertIn("refile-me |", self.kb.read("index/app-navigate.md"))
        # and it is still active
        self.assertNotIn("refile-me", self.kb.read("index/ARCHIVE.md"))

    def test_skills_only_edit_without_refile_row_refused(self):
        path = self._published_fact()
        self._refile(path, "skills: [functional-test]", "skills: [functional-test, app-navigate]")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("REFUSED", res.stderr)
        self.assertIn("gained no", res.stderr)
        self.assertIn('"event": "refile"', res.stderr)

    def test_refile_row_for_a_different_fact_does_not_count(self):
        path = self._published_fact()
        self._refile(path, "skills: [functional-test]", "skills: [functional-test, app-navigate]")
        self.kb.append("lifecycle.jsonl", row(
            fact="someone-else", event="refile", by="human",
            evidence="skills: [a] -> [b]") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("refile-me.md", res.stderr)

    def test_claim_edit_refused_even_with_a_refile_row(self):
        path = self._published_fact()
        self._refile(path, "A zero-row result proves nothing", "A one-row result proves nothing")
        self.kb.append("lifecycle.jsonl", row(
            fact="refile-me", event="refile", by="human", evidence="x") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("frozen field(s) changed: claim", res.stderr)

    def test_skills_and_index_line_together_refused(self):
        path = self._published_fact()
        self._refile(path, "skills: [functional-test]", "skills: [app-navigate]")
        self._refile(path, "zero rows returned", "no rows returned")
        self.kb.append("lifecycle.jsonl", row(
            fact="refile-me", event="refile", by="human", evidence="x") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("frozen field(s) changed: index_line", res.stderr)

    def _published_unverified_fact(self, fid="verify-me"):
        """A published fact with an empty `verify:` — the migration shape."""
        self.kb.add_fact(fid, skills=("functional-test",), extra={"verify": '""'})
        self.assertEqual(self.kb.publish().returncode, 0)
        return self.kb.path("facts/workflow/%s.md" % fid)

    def test_verify_backfill_with_reverify_row_publishes(self):
        """The migration case: a published fact with no check is given one."""
        path = self._published_unverified_fact()
        self._refile(path, 'verify: ""', 'verify: "grep -q buildEmptyScope src/lists/BaseQuery.ts"')
        self.kb.append("lifecycle.jsonl", row(
            fact="verify-me", event="reverify", by="human",
            evidence="verify: '' -> 'grep -q buildEmptyScope src/lists/BaseQuery.ts'") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("LOCAL_ONLY", res.stdout)
        names = self.kb.git("show", "--name-only", "--pretty=format:", "HEAD").stdout
        self.assertIn("facts/workflow/verify-me.md", names)
        self.assertIn("buildEmptyScope", self.kb.read("facts/workflow/verify-me.md"))
        self.assertNotIn("verify-me", self.kb.read("index/ARCHIVE.md"))

    def test_verify_edit_without_reverify_row_refused(self):
        path = self._published_unverified_fact()
        self._refile(path, 'verify: ""', 'verify: "grep -q x src/A.ts"')
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("REFUSED", res.stderr)
        self.assertIn('"event": "reverify"', res.stderr)

    def test_skills_and_verify_edit_needs_both_rows(self):
        path = self._published_unverified_fact()
        self._refile(path, "skills: [functional-test]", "skills: [functional-test, app-navigate]")
        self._refile(path, 'verify: ""', 'verify: "grep -q x src/A.ts"')
        # only the refile row: still refused, and only the missing event is named
        self.kb.append("lifecycle.jsonl", row(
            fact="verify-me", event="refile", by="human",
            evidence="skills: [functional-test] -> [functional-test, app-navigate]") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn('"event": "reverify"', res.stderr)
        self.assertNotIn('"event": "refile"', res.stderr)

    def test_skills_and_verify_edit_with_both_rows_publishes(self):
        path = self._published_unverified_fact()
        self._refile(path, "skills: [functional-test]", "skills: [functional-test, app-navigate]")
        self._refile(path, 'verify: ""', 'verify: "grep -q x src/A.ts"')
        self.kb.append("lifecycle.jsonl", row(
            fact="verify-me", event="refile", by="human",
            evidence="skills: [functional-test] -> [functional-test, app-navigate]") + "\n")
        self.kb.append("lifecycle.jsonl", row(
            fact="verify-me", event="reverify", by="human",
            evidence="verify: '' -> 'grep -q x src/A.ts'") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("verify-me |", self.kb.read("index/app-navigate.md"))

    def test_reverify_of_an_archived_fact_keeps_it_archived(self):
        path = self._published_unverified_fact()
        self.kb.append("lifecycle.jsonl", row(fact="verify-me", event="archive", by="human") + "\n")
        self.assertEqual(self.kb.publish().returncode, 0)
        self._refile(path, 'verify: ""', 'verify: "grep -q x src/A.ts"')
        self.kb.append("lifecycle.jsonl", row(
            fact="verify-me", event="reverify", by="human",
            evidence="verify: '' -> 'grep -q x src/A.ts'") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("verify-me |", self.kb.read("index/ARCHIVE.md"))

    def test_refile_of_an_archived_fact_keeps_it_archived(self):
        path = self._published_fact()
        self.kb.append("lifecycle.jsonl", row(fact="refile-me", event="archive", by="human") + "\n")
        self.assertEqual(self.kb.publish().returncode, 0)
        self._refile(path, "skills: [functional-test]", "skills: [functional-test, app-navigate]")
        self.kb.append("lifecycle.jsonl", row(
            fact="refile-me", event="refile", by="human",
            evidence="skills: [functional-test] -> [functional-test, app-navigate]") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("refile-me |", self.kb.read("index/ARCHIVE.md"))
        self.assertNotIn("refile-me", self.kb.read("index/app-navigate.md"))

    def test_rewritten_middle_ledger_line_refused(self):
        for i in range(3):
            self.kb.append("ledger.jsonl", row(action="add", target="t%d" % i) + "\n")
        self.assertEqual(self.kb.publish().returncode, 0)
        lines = self.kb.read("ledger.jsonl").splitlines()
        lines[1] = row(action="drop", target="rewritten")
        self.kb.write("ledger.jsonl", "\n".join(lines) + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("ledger.jsonl (modified, not a byte-prefix append)", res.stderr)

    def test_truncated_ledger_refused(self):
        self.kb.append("ledger.jsonl", row(action="add", target="a") + "\n")
        self.kb.append("ledger.jsonl", row(action="add", target="b") + "\n")
        self.assertEqual(self.kb.publish().returncode, 0)
        lines = self.kb.read("ledger.jsonl").splitlines()
        self.kb.write("ledger.jsonl", lines[0] + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("not a byte-prefix append", res.stderr)

    def test_new_file_outside_facts_refused(self):
        self.kb.write("notes.md", "scratch\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("notes.md (new file outside facts/)", res.stderr)

    def test_an_authors_first_stats_file_is_published(self):
        """The hit logger creates stats/<author>.jsonl on the author's first
        run; the file is new, and it is the one new path outside facts/ that
        publishes."""
        self.kb.write("stats/asmith.jsonl", stats_row())
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("LOCAL_ONLY", res.stdout)
        shown = self.kb.git("show", "--name-status", "--format=", "HEAD").stdout
        self.assertIn("A\tstats/asmith.jsonl", shown)
        # and the next append to it publishes as an ordinary row append
        self.kb.append("stats/asmith.jsonl", stats_row(fact="another-fact"))
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("M\tstats/asmith.jsonl",
                      self.kb.git("show", "--name-status", "--format=", "HEAD").stdout)

    def test_new_stats_file_must_be_jsonl_directly_under_stats(self):
        self.kb.write("stats/nested/asmith.jsonl", stats_row())
        self.kb.write("stats/notes.txt", "scratch\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("stats/nested/asmith.jsonl (new file outside facts/", res.stderr)
        self.assertIn("stats/notes.txt (new file outside facts/)", res.stderr)

    def test_new_stats_file_with_a_bad_row_fails_lint(self):
        self.kb.write("stats/asmith.jsonl",
                      row(run_id="R-1", author="asmith", event="teleport", fact="x") + "\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("lint.py failed", res.stderr)

    def test_edited_scaffold_file_refused(self):
        with open(self.kb.path("bin/skills.txt"), "a") as fh:
            fh.write("invented-skill\n")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("bin/skills.txt (modified", res.stderr)

    def test_deleted_fact_refused(self):
        self.kb.add_fact("doomed-fact")
        self.assertEqual(self.kb.publish().returncode, 0)
        os.remove(self.kb.path("facts/workflow/doomed-fact.md"))
        res = self.kb.publish()
        self.assertEqual(res.returncode, 3)
        self.assertIn("doomed-fact.md", res.stderr)

    def test_lint_failure_stops_the_publish(self):
        self.kb.add_fact("bad-fact", source="hearsay")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 2)
        self.assertIn("lint.py failed", res.stderr)
        self.assertNotIn("kb: publish", self.kb.git("log", "--oneline").stdout)

    def test_generated_files_are_never_staged(self):
        self.kb.add_fact("gen-fact")
        self.assertEqual(self.kb.publish().returncode, 0)
        names = self.kb.git("show", "--name-only", "--pretty=format:", "HEAD").stdout
        self.assertIn("facts/workflow/gen-fact.md", names)
        self.assertNotIn("index/", names)
        self.assertNotIn("promotions/", names)
        self.assertTrue(os.path.exists(self.kb.path("index/ROUTER.md")))
        self.assertTrue(os.path.exists(self.kb.path("promotions/pending.md")))


class TestSync(PublishCase):
    def test_requires_a_run_id(self):
        res = self.kb.sync()
        self.assertEqual(res.returncode, 1)
        self.assertIn("usage: bash bin/sync.sh <run_id>", res.stderr)

    def test_writes_current_run_and_counts_active_facts(self):
        self.kb.add_fact("counted-one")
        self.kb.add_fact("counted-two", index_line="a second and different index line")
        self.kb.append("lifecycle.jsonl", row(
            fact="counted-two", event="archive", by="human") + "\n")
        res = self.kb.sync("PROJ-1-20260104-jdoe")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip().splitlines()[-1], "KB_OK 1")
        self.assertEqual(self.kb.read(".current-run").strip(),
                         "PROJ-1-20260104-jdoe")

    def test_kb_absent_when_basename_is_wrong(self):
        kb = TempKB(git=True)
        self.addCleanup(kb.cleanup)
        wrong = os.path.join(os.path.dirname(kb.root), "not-the-kb")
        os.rename(kb.root, wrong)
        res = kb.run("bash", os.path.join(wrong, "bin", "sync.sh"), "R-1",
                     cwd=os.path.dirname(wrong))
        self.assertEqual(res.returncode, 0)
        self.assertIn("KB_ABSENT", res.stdout)

    def test_refuses_when_user_email_is_empty(self):
        self.kb.git("config", "--unset", "user.email")
        res = self.kb.run("bash", self.kb.path("bin/sync.sh"),
                          "PROJ-1-20260104-jdoe", env=NO_GLOBAL_GIT)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("user.email is empty", res.stderr)
        self.assertNotIn("KB_OK", res.stdout)
        self.assertFalse(os.path.exists(self.kb.path(".current-run")))


class TestRemote(PublishCase):
    """Network git runs with prompts and the editor's askpass disabled, and a
    token from the environment when one is set (bin/git-remote-env.sh)."""

    def test_publish_pushes_and_prints_pushed(self):
        bare = self.add_bare_remote()
        self.kb.add_fact("remote-fact")
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("PUSHED", res.stdout)
        self.assertNotIn("NOT_PUSHED", res.stdout)
        remote_head = self.kb.run("git", "-C", bare, "rev-parse", "main").stdout.strip()
        self.assertEqual(remote_head, self.kb.git("rev-parse", "main").stdout.strip())

    def test_editor_askpass_is_ignored(self):
        """Cursor/VS Code inject GIT_ASKPASS; a helper that would hang or fail must not matter."""
        self.add_bare_remote()
        self.kb.add_fact("askpass-fact")
        res = self.kb.publish(env={"GIT_ASKPASS": "/usr/bin/false",
                                   "VSCODE_GIT_ASKPASS_MAIN": "/nonexistent/askpass-main.js"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("PUSHED", res.stdout)

    def test_unreachable_remote_prints_not_pushed_fast_and_keeps_the_commit(self):
        self.kb.git("remote", "add", "origin", os.path.join(self.kb.root, "no-such-remote.git"))
        self.kb.add_fact("stranded-fact")
        res = self.kb.publish(env={"KB_ENV_FILE": "/nonexistent/.claude.env"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("NOT_PUSHED", res.stdout)
        self.assertIn("no KB_GIT_TOKEN", res.stderr)
        self.assertIn("kb: publish manual (1 paths)", self.kb.git("log", "--oneline", "-1").stdout)

    def test_empty_publish_in_sync_with_the_remote_does_not_push(self):
        self.add_bare_remote()
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("NOTHING_TO_PUBLISH", res.stdout)
        self.assertNotIn("PUSHED", res.stdout)

    def test_stranded_commit_is_pushed_by_a_later_empty_publish(self):
        """A commit left behind by NOT_PUSHED (or a hand-made chore commit) must reach the
        remote on the next publish, not only on the next publish that has new rows."""
        bare = self.add_bare_remote()
        self.kb.add_fact("stranded-fact")
        self.kb.git("remote", "set-url", "origin", os.path.join(self.kb.root, "no-such-remote.git"))
        res = self.kb.publish(env={"KB_ENV_FILE": "/nonexistent/.claude.env"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("NOT_PUSHED", res.stdout)

        self.kb.git("remote", "set-url", "origin", bare)
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("NOTHING_TO_PUBLISH", res.stdout)
        self.assertIn("1 local commit(s) not yet on origin/main", res.stdout)
        self.assertIn("PUSHED", res.stdout)
        self.assertNotIn("NOT_PUSHED", res.stdout)
        remote_head = self.kb.run("git", "-C", bare, "rev-parse", "main").stdout.strip()
        self.assertEqual(remote_head, self.kb.git("rev-parse", "main").stdout.strip())

    def test_sync_pulls_from_the_remote(self):
        bare = self.add_bare_remote()
        # a second clone publishes a fact; the first clone's sync must see it
        other = self.kb.clone(bare)
        os.makedirs(os.path.join(other, "facts", "workflow"), exist_ok=True)
        with open(os.path.join(other, "facts", "workflow", "from-jane.md"), "w", encoding="utf-8") as fh:
            fh.write(fact_text(fid="from-jane", author="asmith"))
        res = self.kb.run("bash", os.path.join(other, "bin", "publish.sh"), cwd=other)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("PUSHED", res.stdout)
        res = self.kb.sync("PROJ-2-20260108-jdoe")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(os.path.exists(self.kb.path("facts/workflow/from-jane.md")))

    def test_token_helper_names_the_variable_not_the_secret(self):
        """The token must never appear in git's argument list; only `$KB_GIT_TOKEN` may."""
        script = ('. "%s"; printf "%%s\\n" "${KB_GIT_REMOTE_OPTS[@]}"; echo "AUTH=$KB_GIT_AUTH"; '
                  'echo "ASKPASS=${GIT_ASKPASS:-unset}"' % self.kb.path("bin/git-remote-env.sh"))
        res = self.kb.run("bash", "-c", script,
                          env={"KB_GIT_TOKEN": "ghp_SECRET-VALUE", "GIT_ASKPASS": "/usr/bin/false"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("SECRET-VALUE", res.stdout)
        self.assertIn('password=$KB_GIT_TOKEN', res.stdout)
        self.assertIn("username=x-access-token", res.stdout)
        self.assertIn("credential.helper=\n", res.stdout)      # the reset entry
        self.assertIn("AUTH=token", res.stdout)
        self.assertIn("ASKPASS=unset", res.stdout)
        res = self.kb.run("bash", "-c", script, env={"KB_ENV_FILE": "/nonexistent/.claude.env"})
        self.assertIn("AUTH=none", res.stdout)
        self.assertIn("credential.helper=\n", res.stdout)      # keychain still reset without a token
        self.assertNotIn("!f()", res.stdout)

    def test_token_is_read_from_the_env_file_when_the_shell_lacks_it(self):
        env_file = self.kb.write("claude.env",
                                 "OTHER=1\nexport KB_GIT_TOKEN=\"ghp_FROM-FILE\"\n")
        script = ('. "%s"; echo "AUTH=$KB_GIT_AUTH"; [ "$KB_GIT_TOKEN" = "ghp_FROM-FILE" ] '
                  '&& echo "VALUE=ok"; echo "OTHER=${OTHER:-unset}"'
                  % self.kb.path("bin/git-remote-env.sh"))
        res = self.kb.run("bash", "-c", script, env={"KB_ENV_FILE": env_file})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("AUTH=token", res.stdout)
        self.assertIn("VALUE=ok", res.stdout)
        self.assertIn("OTHER=unset", res.stdout)   # only the one line is read, the file is not sourced


class TestTeam(PublishCase):
    """Two clones, two authors, one remote: the baseline every teammate's first
    week exercises."""

    def other_publish(self, other, **kw):
        return self.kb.run("bash", os.path.join(other, "bin", "publish.sh"), cwd=other, **kw)

    def other_write(self, other, rel, text, mode="w"):
        p = os.path.join(other, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, mode, encoding="utf-8") as fh:
            fh.write(text)

    def test_a_second_authors_first_publish_is_pushed(self):
        """Nothing is pre-created by hand: the new author's stats file is born
        in their first run and publishes with it."""
        bare = self.add_bare_remote()
        other = self.kb.clone(bare)
        self.other_write(other, "stats/asmith.jsonl", stats_row())
        res = self.other_publish(other)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("PUSHED", res.stdout)
        res = self.kb.sync("PROJ-2-20260108-jdoe")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(os.path.exists(self.kb.path("stats/asmith.jsonl")))

    def test_concurrent_row_appends_from_two_clones_both_survive(self):
        """Both clones append to the same row files from the same base. The
        second publish must rebase over the first; `merge=union` in
        .gitattributes resolves the overlapping hunk by keeping both rows, so
        the publish still says PUSHED and no row is lost or duplicated."""
        bare = self.add_bare_remote()
        other = self.kb.clone(bare)

        first_ledger = row(run_id="PROJ-1-20260108-jdoe", author="jdoe",
                          action="add", target="first-fact") + "\n"
        first_life = row(run_id="PROJ-1-20260108-jdoe", author="jdoe",
                        fact="first-fact", event="confirm", by="human", evidence="seen") + "\n"
        second_ledger = row(run_id="PROJ-2-20260108-asmith", author="asmith",
                          action="add", target="second-fact") + "\n"
        second_life = row(run_id="PROJ-2-20260108-asmith", author="asmith",
                        fact="second-fact", event="confirm", by="human", evidence="seen") + "\n"

        self.kb.append("ledger.jsonl", first_ledger)
        self.kb.append("lifecycle.jsonl", first_life)
        res = self.kb.publish()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("PUSHED", res.stdout)

        # jane's clone is now one commit behind and appends to the same files
        self.other_write(other, "ledger.jsonl", second_ledger, mode="a")
        self.other_write(other, "lifecycle.jsonl", second_life, mode="a")
        res = self.other_publish(other)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("PUSHED", res.stdout, res.stderr)
        self.assertNotIn("rebase onto origin/main failed", res.stderr)

        res = self.kb.sync("PROJ-3-20260108-jdoe")
        self.assertEqual(res.returncode, 0, res.stderr)
        for rel, mine, theirs in (("ledger.jsonl", first_ledger, second_ledger),
                                  ("lifecycle.jsonl", first_life, second_life)):
            text = self.kb.read(rel)
            self.assertEqual(text.count(mine.strip()), 1, rel)
            self.assertEqual(text.count(theirs.strip()), 1, rel)
            self.assertNotIn("<<<<<<<", text, rel)
            self.assertNotIn(">>>>>>>", text, rel)
            for line in text.splitlines():
                if line.strip():
                    json.loads(line)
        # the rebased commit is itself a true append, so CI's add-only job passes on it
        res = self.kb.run("bash", self.kb.path("bin/check-append.sh"), "HEAD~1", "HEAD")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.kb.git("log", "--oneline", "-1").stdout.split(" ", 1)[1].strip(),
                         "kb: publish manual (2 paths)")


if __name__ == "__main__":
    unittest.main()
