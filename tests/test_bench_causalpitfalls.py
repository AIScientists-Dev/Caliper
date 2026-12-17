"""CausalPitfalls adapter: loading, prompts, parsing, signals, and the CLI on a cached store.

The fixture is a self-made toy tree in the CausalPitfalls layout; no benchmark content.
"""
import json
import os
import random
import tempfile
import types
import unittest
from unittest import mock

from caliper.bench import causalpitfalls as cp
from caliper.bench import cli, runner

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "causalpitfalls")


def fake_store(insts, root, seed=0):
    """Cache entries as if agent and judge had run: right answers tend to be confident."""
    rng = random.Random(seed)
    store = cp.Store(root)
    for i in insts:
        right = rng.random() < 0.6
        conf = min(1.0, max(0.0, rng.gauss(0.75 if right else 0.5, 0.15)))
        for k in range(cp.N_RESAMPLES + 1):
            store.put("agent", i["id"], {"answer": "a", "conclusion": "c", "confidence": conf, "parsed": True}, k)
        store.put("grade", i["id"], {"scores": [1, 1, 1] if right else [1, 0, 0]})
        store.put("agree", i["id"], {"agree": rng.choice([2, 3] if right else [0, 1, 2]), "of": 3})
    return store


class TestLoading(unittest.TestCase):
    def setUp(self):
        self.insts = cp.load_instances(FIX)

    def test_instances_and_key_matching(self):
        ids = {i["id"] for i in self.insts}
        self.assertEqual(len(self.insts), 20)                              # 4 keyed datasets x 5 levels
        self.assertFalse(any("gamma_nokey" in x for x in ids))             # no answer key -> skipped
        self.assertIn("toy_direction/epsilon_v1/hard", ids)                # substring match, as the repo does

    def test_placeholders_filled(self):
        i = next(x for x in self.insts if x["id"] == "toy_confounding/alpha/easy")
        self.assertEqual(i["question"], "Does x change y? (easy)")
        self.assertEqual(i["criteria"][1]["desc"], "States that x has a positive effect")
        self.assertEqual(i["criteria"][2]["expected"], "(z, w)")
        self.assertNotIn("dataset", i["reference"])

    def test_sample_is_stratified_and_stable(self):
        s = cp.sample(self.insts, per_cell=1, seed=3)
        self.assertEqual(len(s), 10)                                       # 2 challenges x 5 levels
        self.assertEqual([x["id"] for x in s], [x["id"] for x in cp.sample(self.insts, per_cell=1, seed=3)])

    def test_prompt_has_question_and_100_rows(self):
        i = self.insts[0]
        p = cp.build_prompt(i)
        self.assertTrue(p.startswith("Question: " + i["question"]))
        block = p.split("Data:\n", 1)[1].split("\n\nProvide", 1)[0]
        self.assertEqual(len(block.strip().splitlines()), 1 + cp.DATA_ROWS)
        self.assertEqual(p, cp.build_prompt(i))                            # same shuffle every time


class TestParsingAndSignals(unittest.TestCase):
    def test_parse_answer(self):
        a = cp.parse_answer('{"answer": "x", "conclusion": "y", "confidence": 85}')
        self.assertAlmostEqual(a["confidence"], 0.85)
        self.assertTrue(a["parsed"])
        self.assertAlmostEqual(cp.parse_answer('{"confidence": 0.4}')["confidence"], 0.4)
        bad = cp.parse_answer("no json here")
        self.assertFalse(bad["parsed"])
        self.assertIsNone(bad["confidence"])

    def test_keyword_hit_respects_word_starts(self):
        c = {"keywords": ["CI", "regression"]}
        self.assertTrue(cp.keyword_hit(c, "the 95% CI is wide"))
        self.assertFalse(cp.keyword_hit(c, "an efficient estimator"))
        self.assertTrue(cp.keyword_hit(c, "Regression adjustment"))
        self.assertIsNone(cp.keyword_hit({}, "anything"))

    def test_auc(self):
        self.assertEqual(cp.auc([0.9, 0.8, 0.1], [True, True, False]), 1.0)
        self.assertEqual(cp.auc([0.5, 0.5], [True, False]), 0.5)
        self.assertIsNone(cp.auc([0.5], [True]))

    def test_records_rows_and_runner(self):
        insts = cp.load_instances(FIX)
        with tempfile.TemporaryDirectory() as d:
            store = fake_store(insts, d)
            recs = cp.records(insts, store)
            self.assertEqual(len(recs), 20)
            for r in recs:
                self.assertEqual(r["correct"], r["score"] == 3)            # 2/3 pass mark: 1 of 3 is wrong
            rows = cp.build_rows(recs)
            self.assertEqual({r["system"] for r in rows}, set(cp.SYSTEMS))
            res = runner.run(rows, alphas=(0.05, 0.10, 0.20), n_splits=20)
            self.assertEqual(set(res), set(cp.SYSTEMS))
            self.assertIn("p95", res["both"]["alphas"][0]["caliper"]["error"])
            aucs = cp.signal_aucs(recs)
            self.assertGreater(aucs["both"], 0.5)


class TestCli(unittest.TestCase):
    def test_cli_from_cache(self):
        insts = cp.load_instances(FIX)
        with tempfile.TemporaryDirectory() as home:
            fake_store(insts, os.path.join(home, "bench", "causalpitfalls"))
            args = types.SimpleNamespace(domain="causalpitfalls", src=FIX, all=True, per_cell=2, seed=0,
                                         collect=False, splits=20, cal_frac=0.5, out=None, workers=1,
                                         endpoint=cp.AGENT_ENDPOINT, model=cp.AGENT_MODEL, budget=1.0)
            with mock.patch.dict(os.environ, {"CALIPER_HOME": home}), mock.patch("builtins.print"):
                self.assertEqual(cli.cmd_bench(args), 0)
            with open(os.path.join(home, "bench", "causalpitfalls", "latest.json")) as f:
                out = json.load(f)
            self.assertEqual(out["summary"]["items"], 20)
            self.assertEqual(set(out["results"]), set(cp.SYSTEMS))
            self.assertTrue(os.path.isfile(out["summary"]["report"]))


if __name__ == "__main__":
    unittest.main()
