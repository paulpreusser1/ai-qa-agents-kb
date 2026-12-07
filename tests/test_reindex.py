import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kbhelpers import TempKB, row


class ReindexCase(unittest.TestCase):
    def setUp(self):
        self.kb = TempKB()
        self.addCleanup(self.kb.cleanup)

    def shard(self, name):
        return self.kb.read("index/%s.md" % name).rstrip("\n").split("\n")


class TestShards(ReindexCase):
    def test_shard_membership(self):
        self.kb.add_fact("alpha-fact", skills=("functional-test", "test-plan-generate"))
        self.kb.add_fact("beta-fact", skills=("app-navigate",),
                         index_line="login page renders but the sidebar is empty")
        res = self.kb.reindex()
        self.assertEqual(res.returncode, 0, res.stderr)

        ft = self.shard("functional-test")
        self.assertTrue(ft[0].startswith("# functional-test · 1 facts · "), ft[0])
        self.assertIn("workflow/alpha-fact | zero rows returned; counts sum but both look wrong", ft)
        self.assertIn("workflow/alpha-fact | zero rows returned; counts sum but both look wrong",
                      self.shard("test-plan-generate"))
        self.assertNotIn("alpha-fact", "\n".join(self.shard("app-navigate")))
        self.assertIn("workflow/beta-fact | login page renders but the sidebar is empty",
                      self.shard("app-navigate"))

    def test_shard_line_is_prefixed_with_the_scope_directory(self):
        """The prefix is the literal path under facts/, so a reader never guesses it."""
        self.kb.add_fact("wf-fact", skills=("regression-scope",))
        self.kb.add_fact("codebase-fact", scope="codebase", skills=("regression-scope",),
                         index_line="list total ignores the default scope filter")
        self.assertEqual(self.kb.reindex().returncode, 0)
        lines = self.shard("regression-scope")[1:]
        self.assertEqual(lines[0].split(" | ")[0], "codebase/codebase-fact")
        self.assertEqual(lines[1].split(" | ")[0], "workflow/wf-fact")
        for line in lines:
            prefix = line.split(" | ")[0]
            self.assertTrue(os.path.exists(self.kb.path("facts/%s.md" % prefix)), prefix)

    def test_every_known_skill_gets_a_shard_even_when_empty(self):
        self.assertEqual(self.kb.reindex().returncode, 0)
        with open(self.kb.path("bin/skills.txt")) as fh:
            skills = [l.strip() for l in fh if l.strip()]
        self.assertEqual(len(skills), 23)
        for s in skills:
            self.assertTrue(os.path.exists(self.kb.path("index/%s.md" % s)), s)
            self.assertEqual(self.shard(s), ["# %s · 0 facts · %s" % (s, self.shard(s)[0].split(" · ")[-1])])

    def test_codebase_and_router_and_archive_exist(self):
        self.kb.add_fact("codebase-thing", scope="codebase", skills=("root-cause-analysis",),
                         index_line="list total ignores the default scope filter")
        self.assertEqual(self.kb.reindex().returncode, 0)
        self.assertIn("codebase/codebase-thing | list total ignores the default scope filter",
                      self.shard("codebase"))
        router = self.kb.read("index/ROUTER.md")
        self.assertIn("index/codebase.md | 1", router)
        self.assertIn("index/ARCHIVE.md | 0", router)
        self.assertIn("index/functional-test.md | 0", router)
        self.assertTrue(self.shard("ARCHIVE")[0].startswith("# ARCHIVE · 0 facts"))


class TestRefusals(ReindexCase):
    def test_line_cap_is_a_hard_failure(self):
        self.kb.add_fact("cap-fact", index_line="x" * 95)
        res = self.kb.reindex()
        self.assertEqual(res.returncode, 1)
        self.assertIn("index line is 106 chars, cap is 100", res.stderr)

    def test_exactly_100_chars_is_accepted_and_the_prefix_is_not_counted(self):
        fid = "cap-fact"
        self.kb.add_fact(fid, index_line="y" * (100 - len(fid) - 3))
        res = self.kb.reindex()
        self.assertEqual(res.returncode, 0, res.stderr)
        line = self.shard("functional-test")[1]
        self.assertTrue(line.startswith("workflow/"))
        self.assertEqual(len(line), 100 + len("workflow/"))

    def test_duplicate_id_refused(self):
        self.kb.add_fact("same-id")
        self.kb.write("facts/codebase/other.md",
                      self.kb.read("facts/workflow/same-id.md").replace(
                          "scope: workflow", "scope: codebase"))
        res = self.kb.reindex()
        self.assertEqual(res.returncode, 1)
        self.assertIn("duplicate id 'same-id'", res.stderr)

    def test_missing_index_line_refused(self):
        self.kb.add_fact("no-line", drop=("index_line",))
        res = self.kb.reindex()
        self.assertEqual(res.returncode, 1)
        self.assertIn("missing `index_line`", res.stderr)

    def test_unparsable_fact_refused(self):
        self.kb.write("facts/workflow/broken.md", "no frontmatter at all\n")
        res = self.kb.reindex()
        self.assertEqual(res.returncode, 1)
        self.assertIn("frontmatter fence", res.stderr)


class TestLifecycleFolding(ReindexCase):
    def test_archived_fact_moves_to_archive_shard(self):
        self.kb.add_fact("gone-fact")
        self.kb.append("lifecycle.jsonl", row(
            fact="gone-fact", event="archive", by="human", run_id="r1") + "\n")
        self.assertEqual(self.kb.reindex().returncode, 0)
        self.assertIn("workflow/gone-fact | zero rows returned; counts sum but both look wrong",
                      self.shard("ARCHIVE"))
        self.assertNotIn("gone-fact", "\n".join(self.shard("functional-test")))

    def test_unarchive_puts_it_back(self):
        self.kb.add_fact("back-fact")
        self.kb.append("lifecycle.jsonl", row(fact="back-fact", event="archive", by="audit") + "\n")
        self.kb.append("lifecycle.jsonl", row(fact="back-fact", event="unarchive", by="audit") + "\n")
        self.assertEqual(self.kb.reindex().returncode, 0)
        self.assertIn("back-fact", "\n".join(self.shard("functional-test")))
        self.assertEqual(self.shard("ARCHIVE")[0].split(" · ")[1], "0 facts")

    def test_supersedes_pointer_archives_the_old_fact(self):
        self.kb.add_fact("old-fact")
        self.kb.add_fact("new-fact", index_line="the corrected line about zero rows",
                         extra={"supersedes": "old-fact"})
        self.assertEqual(self.kb.reindex().returncode, 0)
        self.assertIn("old-fact", "\n".join(self.shard("ARCHIVE")))
        self.assertNotIn("old-fact", "\n".join(self.shard("functional-test")))


class TestNearDuplicateWarning(ReindexCase):
    def test_warns_but_exits_zero(self):
        self.kb.add_fact("one-fact", index_line="zero rows returned but the counts sum")
        self.kb.add_fact("two-fact", index_line="zero rows returned but counts sum")
        res = self.kb.reindex()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("near-identical index lines in functional-test", res.stderr)


if __name__ == "__main__":
    unittest.main()
