import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kbhelpers import TempKB, row

import audit  # noqa: E402  (bin/ is on sys.path via kbhelpers)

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

RUN_A = "PROJ-1-20260107-jdoe"
RUN_B = "PROJ-2-20260108-jdoe"
RUN_C = "PROJ-3-20260108-jdoe"

CANON_FILE = """---
type: Rule
title: %(name)s canon
id: k-%(name)s
budget_tokens: %(budget)d
kb_facts: []
---

# %(name)s - canon

%(body)s
"""


class AuditCase(unittest.TestCase):
    def setUp(self):
        self.kb = TempKB()
        self.addCleanup(self.kb.cleanup)
        self.rules = os.path.join(self.kb.root, "rules")
        os.makedirs(os.path.join(self.rules, "skills"), exist_ok=True)

    def fold(self, **kw):
        kw.setdefault("rules_dir", self.rules)
        return audit.Fold(self.kb.root, **kw)

    def pending(self, *args):
        res = self.kb.audit("--quiet", "--rules-dir", self.rules, *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        return self.kb.read("promotions/pending.md")

    def canon(self, rel, budget=1200, body="- **An entry.** Full method: fact `x`."):
        name = os.path.splitext(os.path.basename(rel))[0]
        self.kb.write("rules/%s" % rel, CANON_FILE % {"name": name, "budget": budget, "body": body})

    def hit(self, fact, run_id, author="jdoe", stats="stats/jdoe.jsonl"):
        self.kb.append(stats, row(event="hit", fact=fact, run_id=run_id, author=author) + "\n")

    def shard_row(self, run_id, stats="stats/jdoe.jsonl"):
        self.kb.append(stats, row(event="shard", shard="functional-test", run_id=run_id) + "\n")

    def recurrence(self, target, run_id=RUN_A, ts="2026-01-08T10:00:00Z", **kw):
        self.kb.append("ledger.jsonl", row(action="recurrence", target=target, run_id=run_id, ts=ts, **kw) + "\n")

    def lifecycle(self, fact, event, by="human", ts="2026-01-05T00:00:00Z", **kw):
        self.kb.append("lifecycle.jsonl", row(fact=fact, event=event, by=by, ts=ts, **kw) + "\n")


class TestPendingFile(AuditCase):
    def test_quiet_writes_every_heading_and_a_footer(self):
        res = self.kb.audit("--quiet")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")
        text = self.kb.read("promotions/pending.md")
        for h in HEADINGS:
            self.assertIn("## %s" % h, text)
        self.assertIn("(none)", text)
        self.assertIn("facts: 0 active, 0 archived", text)
        self.assertIn("ledger rows: 0", text)
        self.assertIn("distinct run_ids: 0", text)
        self.assertIn("Every hit-derived number below is a floor", text)

    def test_non_quiet_prints_the_same_text(self):
        res = self.kb.audit()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, self.kb.read("promotions/pending.md"))

    def test_always_exits_zero_even_with_a_broken_fact(self):
        self.kb.write("facts/workflow/broken.md", "not a fact\n")
        self.assertEqual(self.kb.audit("--quiet").returncode, 0)


class TestFolding(AuditCase):
    def test_last_lifecycle_event_wins(self):
        self.kb.add_fact("one-fact")
        self.lifecycle("one-fact", "archive", by="audit")
        self.assertEqual(len(self.fold().archived), 1)
        self.lifecycle("one-fact", "unarchive", by="audit")
        fold = self.fold()
        self.assertEqual(len(fold.active), 1)
        self.assertEqual(len(fold.archived), 0)

    def test_confirmed_needs_two_distinct_run_ids(self):
        self.kb.add_fact("hit-fact")
        self.hit("hit-fact", "R-1")
        self.hit("hit-fact", "R-1")
        self.assertEqual(self.fold().confirmed(), [])
        self.hit("hit-fact", "R-2")
        self.assertEqual(self.fold().confirmed(), ["hit-fact"])

    def test_unknown_is_not_a_distinct_run_for_confirmed(self):
        self.kb.add_fact("hit-fact")
        self.hit("hit-fact", RUN_A)
        self.hit("hit-fact", "unknown")
        self.assertEqual(self.fold().confirmed(), [])

    def test_team_mode_needs_two_authors(self):
        self.kb.add_fact("hit-fact")
        self.hit("hit-fact", RUN_A, author="jdoe")
        self.hit("hit-fact", RUN_B, author="jdoe")
        os.environ["KB_TEAM_MODE"] = "1"
        try:
            self.assertEqual(self.fold().confirmed(), [])
            self.hit("hit-fact", "PROJ-1-20260109-asmith", author="asmith", stats="stats/asmith.jsonl")
            self.assertEqual(self.fold().confirmed(), ["hit-fact"])
        finally:
            del os.environ["KB_TEAM_MODE"]

    def test_recurrence_credits_target_only_not_dedupe_checked(self):
        """dedupe_checked is what the row was compared against, not what recurred."""
        self.recurrence("real-recurrence", dedupe_checked=["real-recurrence", "bystander-a", "bystander-b"])
        self.assertEqual(self.fold().recurrences, {"real-recurrence": 1})

    def test_recurrence_target_is_counted_even_when_absent_from_dedupe_checked(self):
        self.recurrence("real-recurrence", dedupe_checked=["bystander-a"])
        self.assertEqual(self.fold().recurrences, {"real-recurrence": 1})

    def test_canon_file_targets_get_their_own_heading(self):
        """A recurrence against a canon file is not a fact."""
        self.recurrence(".claude/rules/qa-workflow-common.md")
        self.recurrence(".claude/rules/qa-workflow-common.md")
        self.recurrence("some-fact")
        fold = self.fold()
        self.assertEqual(fold.recurrences, {"some-fact": 1})
        self.assertEqual(fold.canon_recurrences, {".claude/rules/qa-workflow-common.md": 2})
        text = self.pending()
        self.assertIn("## Recurrences against canon files\n\n.claude/rules/qa-workflow-common.md | 2", text)
        self.assertIn("## Recurrences\n\nsome-fact | 1 | no such fact file", text)

    def test_run_denominator_counts_well_formed_ids_in_stats_only(self):
        """Only <TICKET>-<YYYYMMDD>-<author> ids in stats rows are runs."""
        self.shard_row(RUN_A)
        self.hit("f", RUN_A)
        self.hit("f", "PROJ-12-20260108-asmith")
        self.assertEqual(self.fold().run_ids, {RUN_A, "PROJ-12-20260108-asmith"})

    def test_run_denominator_excludes_build_sessions_unknown_and_path_style_runs(self):
        self.kb.append("stats/a.jsonl", row(event="canon", canon_id="k", run_id="SETUP-20260101-jdoe") + "\n")
        self.kb.append("stats/a.jsonl", row(event="canon", canon_id="k", run_id="unknown") + "\n")
        self.kb.append("stats/a.jsonl", row(event="hit", fact="f", run_id="R-1") + "\n")
        self.kb.append("ledger.jsonl", row(action="add", target="x",
                                           run=".claude/output/commands/qa-review/PROJ-1-20260101") + "\n")
        self.kb.append("ledger.jsonl", row(action="add", target="x", run_id="PROJ-1-20260108-jdoe") + "\n")
        self.lifecycle("f", "confirm", run_id="PROJ-2-20260108-jdoe")
        self.assertEqual(self.fold().run_ids, set())
        self.assertIn("distinct run_ids: 0", self.pending())

    def test_unknown_run_hits_still_count_as_hits(self):
        """A standalone skill read (no sync.sh) is a hit, just not a run."""
        self.kb.add_fact("hit-fact")
        self.hit("hit-fact", "unknown")
        fold = self.fold()
        self.assertIn("hit-fact", fold.hits)
        self.assertEqual(fold.run_ids, set())


class TestPromote(AuditCase):
    """The block carries all four load-bearing fields: target file in the
    heading, literal paste text, word count, budget headroom."""

    def test_nominate_canon_yields_a_paste_ready_block(self):
        self.canon("skills/functional-test.md")
        self.kb.add_fact("canon-candidate", extra={"nominate_canon": "true"},
                         body="# Title\n\nThe list total is injected server-side; count rows instead.\n")
        text = self.pending()
        self.assertIn("## Promote: canon-candidate → .claude/rules/skills/functional-test.md", text)
        self.assertIn("Paste this (", text)
        self.assertIn("budget 90)", text)
        self.assertIn("- **A zero-row result proves nothing without a positive control.** The list total", text)
        self.assertIn("Full method: fact `canon-candidate`.", text)
        self.assertIn("Target file is at ", text)
        self.assertIn("tokens of headroom", text)
        self.assertIn("FITS.", text)
        self.assertNotIn("Displaces", text)
        self.assertIn("hit rows are a floor", text)

    def test_confirmed_plus_recurrence_is_proposed_and_confirmed_alone_is_not(self):
        self.canon("skills/functional-test.md")
        self.kb.add_fact("earned-fact")
        self.hit("earned-fact", RUN_A)
        self.hit("earned-fact", RUN_B)
        self.assertNotIn("## Promote: earned-fact", self.pending())
        self.recurrence("earned-fact", run_id=RUN_C)
        text = self.pending()
        self.assertIn("## Promote: earned-fact → .claude/rules/skills/functional-test.md", text)
        self.assertIn("Nominated: confirmed (hits in 2 runs) plus a recurrence", text)
        self.assertIn("1 recurrence (2026-01-08)", text)

    def test_already_canon_pointed_fact_is_not_proposed_again(self):
        self.kb.add_fact("in-canon", extra={"nominate_canon": "true"})
        self.lifecycle("in-canon", "promote",
                       evidence="canon entry in .claude/rules/skills/functional-test.md approved")
        self.assertNotIn("## Promote: in-canon", self.pending())

    def test_over_budget_target_prints_headroom_and_stops(self):
        self.canon("skills/functional-test.md", budget=40, body="- **Old entry.** " + "word " * 40)
        self.kb.add_fact("big-fact", extra={"nominate_canon": "true"})
        text = self.pending()
        self.assertIn("DOES NOT FIT", text)
        self.assertIn("the audit proposes no eviction", text)
        self.assertNotIn("Displaces", text)
        self.assertNotIn("evict ", text.split("DOES NOT FIT")[0])

    def test_target_rule_orchestrator_wins_then_single_skill_then_common(self):
        self.canon("orchestrator.md")
        self.canon("qa-workflow-common.md", budget=500)
        self.canon("skills/functional-test.md")
        self.kb.add_fact("orch-fact", skills=("functional-test", "orchestrator"),
                         extra={"nominate_canon": "true"})
        self.kb.add_fact("single-fact", skills=("app-navigate",), extra={"nominate_canon": "true"},
                         index_line="login page renders but the sidebar is empty")
        self.kb.add_fact("multi-fact", skills=("functional-test", "test-plan-generate"),
                         extra={"nominate_canon": "true"},
                         index_line="two engines return different rows for the same query")
        text = self.pending()
        self.assertIn("## Promote: orch-fact → .claude/rules/orchestrator.md", text)
        self.assertIn("## Promote: single-fact → .claude/rules/skills/app-navigate.md", text)
        self.assertIn("## Promote: multi-fact → .claude/rules/qa-workflow-common.md", text)
        self.assertIn("alternatives: skills/functional-test.md (headroom ", text)
        self.assertIn("skills/test-plan-generate.md (new file, headroom 1200)", text)
        self.assertIn("Target file does not exist yet: create it with `budget_tokens: 1200`", text)

    def test_fact_with_no_known_skill_gets_no_target_and_says_so(self):
        self.kb.add_fact("lost-fact", skills=("not-a-skill",), extra={"nominate_canon": "true"})
        text = self.pending()
        self.assertIn("## Promote: lost-fact → (no target)", text)
        self.assertIn("fact lists no skill from bin/skills.txt", text)

    def test_paste_text_drops_a_paragraph_that_restates_the_claim(self):
        self.kb.add_fact("echo-fact", claim="The cookie sync lives in the browser context, not on disk",
                         body="# T\n\nThe cookie sync lives in the browser context and not on disk.\n")
        text, words, note = audit.paste_text(self.fold().by_id["echo-fact"])
        self.assertIn("restates the claim", note)
        self.assertEqual(text.count("cookie sync"), 1)
        self.assertTrue(text.endswith("Full method: fact `echo-fact`."))

    def test_paste_text_drops_a_paragraph_that_would_break_the_word_budget(self):
        self.kb.add_fact("long-fact", body="# T\n\n" + "different word%d " % 0 + " ".join("w%d" % i for i in range(120)) + "\n")
        text, words, note = audit.paste_text(self.fold().by_id["long-fact"])
        self.assertIn("would be", note)
        self.assertLessEqual(words, audit.ENTRY_WORDS)

    def test_paste_text_skips_headings_tables_and_lists_for_the_first_paragraph(self):
        body = "# Title\n\n| a | b |\n|---|---|\n\n- a list\n\n> a quote\n\nReal prose here.\n"
        self.assertEqual(audit.first_prose_paragraph(body), "Real prose here.")

    def test_without_a_canon_dir_the_block_says_the_budget_is_unknown(self):
        self.kb.add_fact("blind-fact", extra={"nominate_canon": "true"})
        nowhere = os.path.join(self.kb.root, "nowhere")
        res = self.kb.run(sys.executable, self.kb.path("bin/audit.py"), "--quiet", "--rules-dir", nowhere,
                          env={"CLAUDE_PROJECT_DIR": nowhere})
        self.assertEqual(res.returncode, 0, res.stderr)
        text = self.kb.read("promotions/pending.md")
        self.assertIn("## Promote: blind-fact", text)
        self.assertIn("Target file budget: unknown", text)


class TestArchiveProposals(AuditCase):
    def runs(self, n, start=datetime.date(2026, 1, 1)):
        for i in range(n):
            d = start + datetime.timedelta(days=i)
            self.shard_row("PROJ-%d-%s-jdoe" % (5000 + i, d.strftime("%Y%m%d")))

    def test_zero_hits_in_enough_runs_and_no_recurrence_is_proposed(self):
        self.kb.add_fact("silent-fact")
        self.runs(audit.ARCHIVE_RUNS)
        text = self.pending()
        self.assertIn("facts/workflow/silent-fact.md | 0 hits in %d runs since start | proposal only"
                      % audit.ARCHIVE_RUNS, text)
        self.assertIn("0 hits is a floor", text)

    def test_below_the_clock_nothing_is_proposed_and_the_clock_is_printed(self):
        self.kb.add_fact("silent-fact")
        self.runs(audit.ARCHIVE_RUNS - 1)
        text = self.pending()
        self.assertIn("Clock: %d of %d runs" % (audit.ARCHIVE_RUNS - 1, audit.ARCHIVE_RUNS), text)
        self.assertNotIn("silent-fact.md | 0 hits", text)

    def test_only_runs_after_first_seen_run_count(self):
        self.kb.add_fact("young-fact", extra={"first_seen_run": "PROJ-9-20260125-jdoe"})
        self.runs(audit.ARCHIVE_RUNS)   # 2026-01-01 .. 2026-01-20, all before first_seen
        self.assertNotIn("young-fact.md | 0 hits", self.pending())

    def test_a_hit_a_recurrence_or_a_canon_pointer_exempts_the_fact(self):
        self.kb.add_fact("read-fact")
        self.kb.add_fact("recurred-fact", index_line="a second and quite different line about lists")
        self.kb.add_fact("canon-fact", index_line="a third line about something else entirely")
        self.runs(audit.ARCHIVE_RUNS)
        self.hit("read-fact", "unknown")
        self.recurrence("recurred-fact")
        self.lifecycle("canon-fact", "promote", evidence=".claude/rules/skills/functional-test.md")
        text = self.pending()
        for fid in ("read-fact", "recurred-fact", "canon-fact"):
            self.assertNotIn("%s.md | 0 hits" % fid, text)


class TestUnarchive(AuditCase):
    def test_recurrence_after_archive_appends_an_unarchive_row(self):
        self.kb.add_fact("back-fact")
        self.lifecycle("back-fact", "archive", by="human", ts="2026-01-01T00:00:00Z")
        self.recurrence("back-fact", ts="2026-01-08T10:00:00Z")
        text = self.pending()
        rows = [l for l in self.kb.read("lifecycle.jsonl").splitlines() if '"unarchive"' in l]
        self.assertEqual(len(rows), 1)
        self.assertIn('"by": "audit"', rows[0])
        self.assertIn('"fact": "back-fact"', rows[0])
        self.assertIn("back-fact | 1 | was archived; UNARCHIVED by audit", text)
        self.assertIn("facts: 1 active, 0 archived", text)
        # idempotent: a second audit adds nothing
        self.pending()
        self.assertEqual(self.kb.read("lifecycle.jsonl").count('"unarchive"'), 1)

    def test_recurrence_older_than_the_archive_changes_nothing(self):
        self.kb.add_fact("stay-fact")
        self.recurrence("stay-fact", ts="2026-01-01T10:00:00Z")
        self.lifecycle("stay-fact", "archive", by="human", ts="2026-01-05T00:00:00Z")
        text = self.pending()
        self.assertNotIn('"unarchive"', self.kb.read("lifecycle.jsonl"))
        self.assertIn("stay-fact | 1 | archived; recurrence predates the archive", text)

    def test_superseded_fact_is_never_unarchived(self):
        self.kb.add_fact("old-fact")
        self.kb.add_fact("new-fact", index_line="the corrected line about zero rows",
                         extra={"supersedes": "old-fact"})
        self.recurrence("old-fact")
        text = self.pending()
        self.assertNotIn('"unarchive"', self.kb.read("lifecycle.jsonl"))
        self.assertIn("old-fact | 1 | superseded by new-fact; the recurrence should name the successor", text)
        self.assertIn("facts: 1 active, 1 archived", text)

    def test_no_unarchive_flag_reports_without_writing(self):
        self.kb.add_fact("back-fact")
        self.lifecycle("back-fact", "archive", by="human", ts="2026-01-01T00:00:00Z")
        self.recurrence("back-fact", ts="2026-01-08T10:00:00Z")
        self.pending("--no-unarchive")
        self.assertNotIn('"unarchive"', self.kb.read("lifecycle.jsonl"))


class TestIndexLineBugs(AuditCase):
    def test_recurrence_without_a_hit_in_that_run_is_flagged_not_asserted(self):
        self.kb.add_fact("unread-fact")
        self.recurrence("unread-fact", run_id=RUN_A)
        text = self.pending()
        self.assertIn("## Index line bugs (unconfirmed)\n\nUnconfirmed.", text)
        self.assertIn("unread-fact | recurred in %s with no hit row in that run | shards: functional-test" % RUN_A, text)
        self.assertIn("leave no row", text)

    def test_recurrence_with_a_hit_in_the_same_run_is_not_listed(self):
        self.kb.add_fact("read-fact")
        self.hit("read-fact", RUN_A)
        self.recurrence("read-fact", run_id=RUN_A)
        self.assertNotIn("read-fact | recurred", self.pending())

    def test_ledger_flag_rows_against_index_shards_are_surfaced(self):
        self.kb.append("ledger.jsonl", row(action="flag", target="index/orchestrator.md", run_id=RUN_B,
                                           skill="orchestrator", entry="shard omits cookie-sync") + "\n")
        self.assertIn("index/orchestrator.md | flagged by orchestrator in %s | shard omits cookie-sync" % RUN_B,
                      self.pending())


class TestDuplicates(AuditCase):
    def test_near_identical_lines_in_one_shard_are_listed(self):
        self.kb.add_fact("one-fact", index_line="zero rows returned but the counts sum")
        self.kb.add_fact("two-fact", index_line="zero rows returned but counts sum")
        text = self.pending()
        self.assertIn("functional-test | one-fact ~ two-fact | jaccard ", text)

    def test_same_lines_in_different_shards_are_not_duplicates(self):
        self.kb.add_fact("one-fact", skills=("functional-test",), index_line="zero rows returned but the counts sum")
        self.kb.add_fact("two-fact", skills=("app-navigate",), index_line="zero rows returned but counts sum")
        self.assertIn("## Duplicates\n\n(none)", self.pending())

    def test_archived_facts_are_not_compared(self):
        self.kb.add_fact("one-fact", index_line="zero rows returned but the counts sum")
        self.kb.add_fact("two-fact", index_line="zero rows returned but counts sum")
        self.lifecycle("two-fact", "archive")
        self.assertIn("## Duplicates\n\n(none)", self.pending())


class TestNonConformingCommits(unittest.TestCase):
    def setUp(self):
        self.kb = TempKB(git=True)
        self.addCleanup(self.kb.cleanup)

    def section(self):
        res = self.kb.audit("--quiet")
        self.assertEqual(res.returncode, 0, res.stderr)
        text = self.kb.read("promotions/pending.md")
        return text.split("## Non-conforming commits\n\n")[1].split("\n## ")[0]

    def test_scaffold_commit_is_listed_and_a_fact_publish_is_not(self):
        sec = self.section()
        self.assertIn("scaffold | ", sec)
        self.assertIn("bin/", sec)
        self.kb.add_fact("good-fact")
        self.kb.append("ledger.jsonl", row(action="add", target="good-fact") + "\n")
        self.kb.git("add", "--", "facts/workflow/good-fact.md", "ledger.jsonl")
        self.kb.git("commit", "-q", "-m", "kb: publish manual (2 paths)")
        sec = self.section()
        self.assertNotIn("kb: publish manual", sec)
        self.assertIn("scaffold | ", sec)

    def test_a_new_stats_file_is_conforming_but_not_a_nested_one(self):
        self.kb.write("stats/asmith.jsonl", row(
            run_id="PROJ-1-20260104-asmith", author="asmith", event="hit",
            fact="example-fact", agent="sub", tool="Read") + "\n")
        self.kb.git("add", "--", "stats/asmith.jsonl")
        self.kb.git("commit", "-q", "-m", "kb: publish PROJ-1-20260104-asmith (1 paths)")
        self.kb.write("stats/nested/asmith.jsonl", "")
        self.kb.git("add", "--", "stats/nested/asmith.jsonl")
        self.kb.git("commit", "-q", "-m", "raw nested stats")
        sec = self.section()
        self.assertNotIn("kb: publish PROJ-1-20260104-asmith", sec)
        self.assertIn("raw nested stats | 1 path: stats/nested/asmith.jsonl", sec)

    def test_edited_fact_without_a_lifecycle_row_is_listed(self):
        self.kb.add_fact("edit-fact")
        self.kb.git("add", "--", "facts/workflow/edit-fact.md")
        self.kb.git("commit", "-q", "-m", "kb: publish manual (1 paths)")
        self.kb.write("facts/workflow/edit-fact.md",
                      self.kb.read("facts/workflow/edit-fact.md").replace("Full method", "Edited method"))
        self.kb.git("add", "--", "facts/workflow/edit-fact.md")
        self.kb.git("commit", "-q", "-m", "raw edit")
        sec = self.section()
        self.assertIn("raw edit | 1 path: facts/workflow/edit-fact.md", sec)

    def test_no_git_history_is_reported_not_fatal(self):
        kb = TempKB()
        self.addCleanup(kb.cleanup)
        res = kb.audit("--quiet")
        self.assertEqual(res.returncode, 0)
        self.assertIn("(git history not readable", kb.read("promotions/pending.md"))


class TestMaintenanceDue(AuditCase):
    def test_never_run_is_due(self):
        self.assertIn("kb-maintain has never run (no `_maintain` confirm row)", self.pending())

    def test_recent_maintain_is_not_due_and_old_one_is(self):
        recent = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=2))
        self.lifecycle("_maintain", "confirm", by="maintain", ts=recent.strftime("%Y-%m-%dT%H:%M:%SZ"))
        text = self.pending()
        self.assertIn("## Maintenance due\n\n(none)", text)
        old = recent - datetime.timedelta(days=60)
        self.kb.write("lifecycle.jsonl", "")
        self.lifecycle("_maintain", "confirm", by="maintain", ts=old.strftime("%Y-%m-%dT%H:%M:%SZ"))
        text = self.pending()
        self.assertIn("days ago (limit %d)" % audit.MAINTENANCE_DAYS, text)

    def test_recurrence_on_a_permanent_fact_is_due(self):
        self.kb.add_fact("perm-fact", durability="permanent")
        self.kb.add_fact("env-fact", durability="environment", index_line="a wholly different line about the env")
        self.recurrence("perm-fact")
        self.recurrence("env-fact")
        text = self.pending()
        self.assertIn("perm-fact | recurrence names a permanent fact (1)", text)
        self.assertNotIn("env-fact | recurrence names a permanent", text)
        self.assertIn("perm-fact | 1 | permanent → maintenance due", text)


if __name__ == "__main__":
    unittest.main()
