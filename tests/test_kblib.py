import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kbhelpers  # noqa: F401  (puts bin/ on sys.path)
import kblib


SAMPLE = """---
id: filter-count-assertions          # slug, unique, never reused
scope: workflow                      # workflow | codebase
skills: [functional-test, test-plan-generate]
index_line: "zero rows returned; counts sum but both look wrong"   # <=100 chars
symptoms:                            # what was seen BEFORE the cause was known
  - "filter returned zero rows"      # no fix vocabulary
  - 'total-count attribute disagrees with text'
claim: "A zero-row filter result proves nothing without a positive control"
author: jdoe
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-123
first_seen_run: PROJ-123-20260103-jdoe
source: capture
durability: permanent
verify: |
  grep -q "applyDefaultScope" src/lists/ProjectListQuery.ts
supersedes: null
nominate_canon: false
---
# Title
Body. No length cap.
"""


class TestFrontmatter(unittest.TestCase):
    def setUp(self):
        self.data, self.body = kblib.parse_frontmatter(SAMPLE, "sample.md")

    def test_scalars(self):
        self.assertEqual(self.data["id"], "filter-count-assertions")
        self.assertEqual(self.data["scope"], "workflow")
        self.assertEqual(self.data["ticket"], "PROJ-123")

    def test_trailing_comment_is_stripped_but_not_inside_quotes(self):
        self.assertEqual(
            self.data["index_line"], "zero rows returned; counts sum but both look wrong"
        )

    def test_inline_list(self):
        self.assertEqual(self.data["skills"], ["functional-test", "test-plan-generate"])

    def test_block_list_both_quote_styles(self):
        self.assertEqual(
            self.data["symptoms"],
            ["filter returned zero rows", "total-count attribute disagrees with text"],
        )

    def test_block_scalar(self):
        self.assertEqual(
            self.data["verify"],
            'grep -q "applyDefaultScope" src/lists/ProjectListQuery.ts\n',
        )

    def test_null_and_bool(self):
        self.assertIsNone(self.data["supersedes"])
        self.assertIs(self.data["nominate_canon"], False)

    def test_body(self):
        self.assertIn("# Title", self.body)

    def test_missing_fence_raises(self):
        with self.assertRaises(kblib.KbError):
            kblib.parse_frontmatter("no frontmatter here\n", "x.md")

    def test_unclosed_fence_raises(self):
        with self.assertRaises(kblib.KbError):
            kblib.parse_frontmatter("---\nid: x\n", "x.md")

    def test_duplicate_key_raises(self):
        with self.assertRaises(kblib.KbError):
            kblib.parse_frontmatter("---\nid: x\nid: y\n---\n", "x.md")


class TestFolding(unittest.TestCase):
    def test_default_is_active(self):
        self.assertEqual(kblib.state_of("anything", {}), "active")

    def test_last_event_wins(self):
        rows = [
            {"fact": "a", "event": "archive"},
            {"fact": "a", "event": "unarchive"},
            {"fact": "b", "event": "confirm"},
            {"fact": "b", "event": "stale"},
        ]
        folded = kblib.fold_lifecycle(rows)
        self.assertEqual(kblib.state_of("a", folded), "active")
        self.assertEqual(kblib.state_of("b", folded), "archived")

    def test_supersede_event_archives_the_named_fact(self):
        folded = kblib.fold_lifecycle([{"fact": "old", "event": "supersede"}])
        self.assertEqual(kblib.state_of("old", folded), "archived")

    def test_refile_changes_no_state(self):
        """`refile` is filing, not a state change."""
        folded = kblib.fold_lifecycle([
            {"fact": "arch", "event": "archive"},
            {"fact": "arch", "event": "refile"},
            {"fact": "live", "event": "refile"},
        ])
        self.assertEqual(kblib.state_of("arch", folded), "archived")
        self.assertEqual(kblib.state_of("live", folded), "active")
        self.assertNotIn("live", folded)

    def test_unknown_event_is_ignored(self):
        folded = kblib.fold_lifecycle([{"fact": "a", "event": "nonsense"}])
        self.assertEqual(kblib.state_of("a", folded), "active")


class TestJaccard(unittest.TestCase):
    def test_identical(self):
        a = kblib.tokens("zero rows returned")
        self.assertEqual(kblib.jaccard(a, a), 1.0)

    def test_disjoint(self):
        self.assertEqual(
            kblib.jaccard(kblib.tokens("alpha"), kblib.tokens("beta")), 0.0
        )


if __name__ == "__main__":
    unittest.main()


class TestFactDiffKind(unittest.TestCase):
    def test_unchanged(self):
        self.assertEqual(kblib.fact_diff_kind(SAMPLE, SAMPLE), ("unchanged", ""))

    def test_skills_only_is_a_refile(self):
        edited = SAMPLE.replace("skills: [functional-test, test-plan-generate]",
                                "skills: [functional-test, test-plan-generate, orchestrator]")
        kind, detail = kblib.fact_diff_kind(SAMPLE, edited)
        self.assertEqual(kind, "refile")
        self.assertEqual(detail, "skills: [functional-test, test-plan-generate] -> "
                                 "[functional-test, test-plan-generate, orchestrator]")

    def test_claim_change_is_frozen(self):
        edited = SAMPLE.replace("A zero-row filter result", "A one-row filter result")
        kind, detail = kblib.fact_diff_kind(SAMPLE, edited)
        self.assertEqual(kind, "frozen")
        self.assertIn("claim", detail)

    def test_skills_plus_index_line_is_frozen(self):
        edited = SAMPLE.replace("skills: [functional-test, test-plan-generate]",
                                "skills: [orchestrator]")
        edited = edited.replace("zero rows returned", "no rows returned")
        kind, detail = kblib.fact_diff_kind(SAMPLE, edited)
        self.assertEqual(kind, "frozen")
        self.assertIn("index_line", detail)
        self.assertNotIn("skills", detail)

    def test_body_change_is_frozen(self):
        edited = SAMPLE.replace("Body. No length cap.", "Body. Rewritten.")
        self.assertEqual(kblib.fact_diff_kind(SAMPLE, edited)[0], "frozen")

    def test_verify_only_is_a_reverify(self):
        edited = SAMPLE.replace(
            'grep -q "applyDefaultScope" src/lists/ProjectListQuery.ts',
            'grep -q "buildEmptyScope" src/lists/BaseQuery.ts')
        kind, detail = kblib.fact_diff_kind(SAMPLE, edited)
        self.assertEqual(kind, "reverify")
        self.assertIn("verify:", detail)
        self.assertIn("buildEmptyScope", detail)

    def test_verify_backfilled_from_empty_is_a_reverify(self):
        """The migration case: a fact published with no check gains one."""
        blank = SAMPLE.replace(
            'verify: |\n  grep -q "applyDefaultScope" '
            'src/lists/ProjectListQuery.ts\n',
            'verify: ""\n')
        self.assertIn('verify: ""', blank)
        kind, _ = kblib.fact_diff_kind(blank, SAMPLE)
        self.assertEqual(kind, "reverify")

    def test_skills_plus_verify_needs_both_events(self):
        edited = SAMPLE.replace("skills: [functional-test, test-plan-generate]",
                                "skills: [orchestrator]")
        edited = edited.replace("applyDefaultScope", "buildEmptyScope")
        kind, detail = kblib.fact_diff_kind(SAMPLE, edited)
        self.assertEqual(kind, "refile+reverify")
        self.assertIn("skills:", detail)
        self.assertIn("verify:", detail)

    def test_verify_plus_claim_is_frozen(self):
        edited = SAMPLE.replace("applyDefaultScope", "buildEmptyScope")
        edited = edited.replace("A zero-row filter result", "A one-row filter result")
        kind, detail = kblib.fact_diff_kind(SAMPLE, edited)
        self.assertEqual(kind, "frozen")
        self.assertIn("claim", detail)
        self.assertNotIn("verify:", detail)


class TestReverifyIsStateNeutral(unittest.TestCase):
    def test_reverify_does_not_revive_an_archived_fact(self):
        folded = kblib.fold_lifecycle([
            {"fact": "a", "event": "archive"},
            {"fact": "a", "event": "reverify"},
        ])
        self.assertEqual(kblib.state_of("a", folded), "archived")

    def test_reverify_alone_leaves_the_fact_active_and_unrecorded(self):
        folded = kblib.fold_lifecycle([{"fact": "a", "event": "reverify"}])
        self.assertEqual(kblib.state_of("a", folded), "active")
        self.assertNotIn("a", folded)

    def test_reverify_is_a_known_event(self):
        self.assertIn("reverify", kblib.LIFECYCLE_EVENTS)
        self.assertIn("reverify", kblib.STATE_NEUTRAL_EVENTS)
        self.assertEqual(kblib.MUTABLE_KEY_EVENTS["verify"], "reverify")
