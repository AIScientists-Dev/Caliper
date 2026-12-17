"""Lessons from corrections: extraction, shadow evaluation, gating, export (never written)."""
import os
import random
import shutil
import tempfile
import unittest

from caliper.console.lessons import (LessonStore, extract_rule_based, fires, proposed_diff,
                                     score_lessons)


class TestExtract(unittest.TestCase):
    def test_rules_from_corrections(self):
        got = extract_rule_based("No, never use `git push --force` on main again.")
        self.assertTrue(got["rule"].startswith("Never"))
        self.assertEqual(got["check"]["fires_when"], "present")
        self.assertTrue(fires({"check": got["check"]}, {"any": "git push --force origin main"}))
        zh = extract_rule_based("不对，不要把字幕放在画面上方。")
        self.assertTrue(zh["rule"].startswith("不要"))
        self.assertIsNone(extract_rule_based("需不需要再看一下？"))
        self.assertIsNone(extract_rule_based("thanks"))

    def test_check_targets_and_absent(self):
        l = {"check": {"target": "commands", "pattern": r"pytest", "fires_when": "absent"}}
        self.assertTrue(fires(l, {"commands": "npm run build"}))
        self.assertFalse(fires(l, {"commands": "pytest -q"}))
        self.assertFalse(fires({"check": {"target": "any", "pattern": "(", "fires_when": "present"}}, {"any": "x"}))


class TestShadowGate(unittest.TestCase):
    def evals(self, lid, useful, n=400, seed=0):
        rng = random.Random(seed)
        out = []
        for _ in range(n):
            wrong = rng.random() < 0.08
            fired = (rng.random() < (0.6 if wrong else 0.03)) if useful else (rng.random() < 0.1)
            out.append((lid, fired, "wrong" if wrong else "right"))
        return out

    def test_useful_lesson_is_kept_useless_retired(self):
        good = {"id": "g", "check": {"pattern": "x"}, "rule": "r"}
        bad = {"id": "b", "check": {"pattern": "y"}, "rule": "r"}
        score_lessons([good, bad], self.evals("g", True) + self.evals("b", False, n=3000, seed=1))
        self.assertEqual(good["status"], "kept")
        self.assertEqual(bad["status"], "retired")
        self.assertGreater(good["shadow"]["precision"], 0.4)

    def test_no_check_stays_testing(self):
        l = {"id": "n", "check": None, "rule": "r"}
        score_lessons([l], [("n", False, "wrong")])
        self.assertEqual(l["status"], "testing")


class TestStoreAndExport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_store_dedups_and_diff_is_not_written(self):
        st = LessonStore(os.path.join(self.tmp, "lessons"))
        got = {"rule": "Never push to main", "check": {"target": "commands", "pattern": "push origin main",
                                                        "fires_when": "present"}}
        a = st.add("proj", "code", "j1", "don't push to main, token=abcd1234efgh", got)
        st.add("proj", "code", "j2", "again: don't push to main", got)
        ls = st.load("proj")
        self.assertEqual(len(ls), 1)
        self.assertEqual(len(ls[0]["sources"]), 2)
        self.assertNotIn("abcd1234efgh", open(st._path("proj")).read())
        ls[0]["status"] = "kept"
        ls[0]["shadow"] = {"fired": 6, "fired_wrong": 4}
        md = os.path.join(self.tmp, "AGENTS.md")
        with open(md, "w") as f:
            f.write("# Agents\n")
        diff = proposed_diff(md, ls)
        self.assertIn("+- Never push to main", diff)
        self.assertEqual(open(md).read(), "# Agents\n")       # never written
        self.assertEqual(a["status"], "testing")


if __name__ == "__main__":
    unittest.main()
