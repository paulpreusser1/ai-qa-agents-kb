"""Tests for bin/canon-budget.py."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "bin", "canon-budget.py")


def canon_text(budget: int, body: str, with_budget: bool = True) -> str:
    fm = ["---", "type: Rule", "id: k-test", "source: human"]
    if with_budget:
        fm.append("budget_tokens: %d" % budget)
    fm.append("---")
    return "\n".join(fm) + "\n" + body


class CanonBudgetCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="canon-budget-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def write(self, name: str, text: str) -> str:
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def run_budget(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, SCRIPT, *args],
                              capture_output=True, text=True)

    def test_under_budget_ok(self):
        p = self.write("common.md", canon_text(1200, "# Canon\n\n- one short rule\n"))
        res = self.run_budget(p)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn(" OK (headroom ", res.stdout)
        self.assertIn("/1200", res.stdout)

    def test_over_budget_fails(self):
        p = self.write("big.md", canon_text(10, "# Canon\n\n" + "word " * 200))
        res = self.run_budget(p)
        self.assertEqual(res.returncode, 1)
        self.assertIn(" OVER (headroom -", res.stdout)

    def test_exact_boundary_is_ok(self):
        # Build a file whose length is exactly 4 * budget characters.
        budget = 100
        head = canon_text(budget, "")
        pad = 4 * budget - len(head)
        self.assertGreater(pad, 0)
        p = self.write("edge.md", head + "x" * pad)
        res = self.run_budget(p)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("%d/%d OK" % (budget, budget), res.stdout)
        # One more character tips it over.
        p2 = self.write("edge2.md", head + "x" * (pad + 1))
        res2 = self.run_budget(p2)
        self.assertEqual(res2.returncode, 1)
        self.assertIn("%d/%d OVER" % (budget + 1, budget), res2.stdout)

    def test_missing_budget_fails(self):
        p = self.write("nobudget.md", canon_text(0, "# Canon\n", with_budget=False))
        res = self.run_budget(p)
        self.assertEqual(res.returncode, 1)
        self.assertIn("budget_tokens", res.stdout)

    def test_unparsable_frontmatter_fails(self):
        p = self.write("broken.md", "# no frontmatter at all\n")
        res = self.run_budget(p)
        self.assertEqual(res.returncode, 1)
        self.assertIn("ERROR", res.stdout)

    def test_directory_recurses_and_one_over_fails_all(self):
        self.write("common.md", canon_text(1200, "# ok\n"))
        self.write("skills/functional-test.md", canon_text(5, "# over\n" + "y" * 100))
        res = self.run_budget(self.dir)
        self.assertEqual(res.returncode, 1)
        self.assertEqual(res.stdout.count("\n"), 2)
        self.assertIn("common.md", res.stdout)
        self.assertIn("functional-test.md", res.stdout)

    def test_json_output(self):
        p = self.write("common.md", canon_text(400, "# ok\n"))
        res = self.run_budget(p, "--json")
        self.assertEqual(res.returncode, 0, res.stdout)
        data = json.loads(res.stdout)
        self.assertEqual(len(data), 1)
        row = data[0]
        self.assertEqual(row["budget"], 400)
        self.assertEqual(row["headroom"], 400 - row["tokens"])
        self.assertTrue(row["ok"])
        self.assertIsNone(row["error"])

    def test_no_md_files_is_usage_error(self):
        res = self.run_budget(self.dir)
        self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
