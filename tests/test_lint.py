import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kbhelpers import TempKB, row


class LintCase(unittest.TestCase):
    def setUp(self):
        self.kb = TempKB()
        self.addCleanup(self.kb.cleanup)


class TestFactSchema(LintCase):
    def test_clean_fact_passes(self):
        self.kb.add_fact("good-fact")
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_missing_required_field(self):
        self.kb.add_fact("no-claim", drop=("claim",))
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("missing required field `claim`", res.stderr)

    def test_id_must_match_filename(self):
        self.kb.write("facts/workflow/other-name.md",
                      self.kb.read(self.kb.add_fact("real-name")))
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("does not match filename stem", res.stderr)

    def test_id_slug_shape(self):
        self.kb.add_fact("placeholder")
        self.kb.write("facts/workflow/Bad_Id.md",
                      self.kb.read("facts/workflow/placeholder.md").replace(
                          "id: placeholder", "id: Bad_Id"))
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("must match ^[a-z0-9][a-z0-9-]*$", res.stderr)

    def test_scope_must_match_directory(self):
        self.kb.write("facts/codebase/misplaced.md",
                      self.kb.read(self.kb.add_fact("misplaced")))
        os.remove(self.kb.path("facts/workflow/misplaced.md"))
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("lives under facts/codebase/ but scope is 'workflow'", res.stderr)

    def test_unknown_skill_refused(self):
        self.kb.add_fact("odd-skill", skills=("not-a-real-skill",))
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("is not in bin/skills.txt", res.stderr)

    def test_index_line_cap(self):
        self.kb.add_fact("long-line", index_line="z" * 95)
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("rendered index line is 107 chars", res.stderr)

    def test_symptom_length_cap(self):
        self.kb.add_fact("long-symptom", symptoms=["q" * 61 + " 404"])
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("symptom is 65 chars (cap 60)", res.stderr)

    def test_symptom_needs_a_greppable_literal(self):
        self.kb.add_fact("vague", symptoms=["the page looked odd"])
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("no symptom contains a literal greppable string", res.stderr)

    def test_fix_vocabulary_is_a_warning_only(self):
        self.kb.add_fact("remedy", symptoms=['always use "positive control" first'])
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("fix vocabulary", res.stderr)

    def test_fix_vocabulary_matches_whole_words_only(self):
        """`use` must not fire inside `cause` or `because`, nor
        `fix` inside `prefix`, nor `solution` inside `resolution`."""
        self.kb.add_fact("substrings", symptoms=[
            "handover names a cause the agent cannot reproduce",
            "order_item_location rows overlap because locations repeat",
            "label prefix [FE] missing on PROJ-1 resolution screen",
        ])
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("fix vocabulary", res.stderr)

    def test_fix_vocabulary_still_fires_on_the_bare_word(self):
        self.kb.add_fact("bare-words", symptoms=[
            "must click 'Save' twice",
            "the fix for PROJ-1 never landed",
        ])
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("fix vocabulary 'must'", res.stderr)
        self.assertIn("fix vocabulary 'fix'", res.stderr)
        self.assertIn("fix vocabulary 'never'", res.stderr)

    def test_enum_fields(self):
        self.kb.add_fact("bad-enums", source="hearsay", durability="forever")
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("source 'hearsay' not in", res.stderr)
        self.assertIn("durability 'forever' not in", res.stderr)

    def test_unknown_key_is_a_warning(self):
        self.kb.add_fact("extra-key", extra={"mood": "grumpy"})
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("unknown frontmatter key 'mood'", res.stderr)


class TestRowSchema(LintCase):
    def test_row_without_uuid_fails(self):
        self.kb.append("ledger.jsonl", json.dumps(
            {"ts": "2026-01-04T00:00:00Z", "action": "add"}) + "\n")
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("missing `uuid`", res.stderr)

    def test_duplicate_uuid_fails(self):
        line = row(action="add", target="x")
        self.kb.append("ledger.jsonl", line + "\n" + line + "\n")
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("duplicate uuid", res.stderr)

    def test_bad_action_enum(self):
        self.kb.append("ledger.jsonl", row(action="obliterate") + "\n")
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("action 'obliterate' not in", res.stderr)

    def test_lifecycle_needs_fact_event_and_by(self):
        self.kb.append("lifecycle.jsonl", row(event="archive") + "\n")
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("missing `fact`", res.stderr)
        self.assertIn("missing `by`", res.stderr)

    def test_stats_enums(self):
        self.kb.write("stats/jdoe.jsonl",
                      row(event="hit", fact="x", agent="sub", tool="Read") + "\n")
        self.assertEqual(self.kb.lint("--all").returncode, 0)
        self.kb.append("stats/jdoe.jsonl", row(event="peek", agent="ghost") + "\n")
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("event 'peek' not in", res.stderr)
        self.assertIn("agent 'ghost' not in", res.stderr)

    def test_invalid_json_line(self):
        self.kb.append("ledger.jsonl", "{not json}\n")
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 1)
        self.assertIn("invalid JSON", res.stderr)

    def test_path_style_run_in_ledger_row_is_tolerated(self):
        """Rows imported from a path-style log carry `run`, no run_id/author/skill. Only uuid is required."""
        self.kb.append("ledger.jsonl", row(
            run=".claude/output/commands/qa-review/PROJ-1-20260101",
            run_id=None, author=None, skill=None, dedupe_checked=[],
            action="add", target=".claude/rules/skills/app-navigate.md",
            entry="something", category="tooling", source="backfill") + "\n")
        res = self.kb.lint("--all")
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
